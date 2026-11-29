// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors.
//! A bounded coarse structure-tensor grid is an acquisition proposal mask only. Flooded near-direction cells admit expanded component bounds; neither admission nor rejection proves a barcode exists or is absent. Preparation resumes under the caller's absolute deadline.
//! Image-only proposal regions; never framing, payload or barcode-absence evidence.
use crate::execution::MatrixImage;
use super::search::BarSeed;

const SIDE: usize = 256;
const CAPACITY: usize = SIDE * SIDE;

#[derive(Clone, Copy, PartialEq)]
enum Phase { Start, Cells, Seeds, Flood, Fill, Done }

/// Result of one bounded gradient preparation advance; no source borrow escapes.
pub(super) enum RegionStep {
    /// Preparation remains incomplete; resume with the same image and deadline.
    Progress,
    /// The admission grid is fully prepared and can be queried.
    Complete,
    /// The original deadline is expired or undefined; partial work is not admission.
    Deadline
}

/// Reusable coarse gradient admission state with fixed-capacity grids and flood queue; not barcode-absence evidence.
pub(super) struct SourceRegions {
    directions: Box<[u8]>,
    admitted: Box<[u8]>,
    queue: Box<[u32]>,
    phase: Phase,
    cell: usize,
    columns: usize,
    rows: usize,
    width: usize,
    height: usize,
    cursor: usize,
    sweep: usize,
    head: usize,
    tail: usize,
    bounds: [usize; 4],
    tangent: [i32; 2],
    projected: [i32; 2],
    fill_row: usize,
}

/// Compare the caller's absolute clock deadline without granting a fresh budget.
#[inline]
fn expired(deadline: f64) -> bool {
    deadline.is_nan() || crate::clock::perf_counter() >= deadline
}

impl SourceRegions {
    /// Allocate the fixed 256-by-256 direction/admission grids and flood queue once; no source image is retained.
    pub(super) fn new() -> Self {
        Self {
            directions: vec![0; CAPACITY].into_boxed_slice(),
            admitted: vec![0; CAPACITY].into_boxed_slice(),
            queue: vec![0; CAPACITY].into_boxed_slice(),
            phase: Phase::Start, cell: 1, columns: 0, rows: 0, width: 0, height: 0,
            cursor: 0, sweep: 0, head: 0, tail: 0, bounds: [0; 4], fill_row: 0,
            tangent: [0; 2], projected: [0; 2],
        }
    }

    /// Invalidate the completed grid without reallocating; the next advance initializes dimensions and all reachable cells.
    pub(super) fn reset(&mut self) {
        self.phase = Phase::Start;
        self.columns = 0;
        self.rows = 0;
    }

    /// Report whether every gradient component has been processed; partial grids are not queryable.
    pub(super) fn ready(&self) -> bool { self.phase == Phase::Done }

    /// Test a pixel point against the completed admission grid; incomplete preparation and outside coordinates are never admitted.
    pub(super) fn contains(&self, point: [f64; 2]) -> bool {
        self.ready() && point[0] >= 0. && point[1] >= 0.
            && point[0] < self.width as f64 && point[1] < self.height as f64
            && self.admitted[(point[1] as usize / self.cell) * self.columns
                + point[0] as usize / self.cell] != 0
    }

    /// Admit a measured run when either physical endpoint lies in a prepared gradient region; the test is independent of barcode framing.
    pub(super) fn admits_bar(&self, seed: BarSeed) -> bool {
        self.contains(seed.point) || self.contains([
            seed.point[0] + seed.direction[0] * seed.width,
            seed.point[1] + seed.direction[1] * seed.width,
        ])
    }

    /// Accumulate central-difference tensor products on a cell's two-pixel lattice; return zero for incoherent/flat source and 1..=8 for gradient bins.
    fn direction(&self, image: MatrixImage<'_>, index: usize, deadline: f64) -> Option<u8> {
        let left = (index % self.columns) * self.cell;
        let top = (index / self.columns) * self.cell;
        let right = (left + self.cell).min(self.width.saturating_sub(1));
        let bottom = (top + self.cell).min(self.height.saturating_sub(1));
        let pixels = image.pixels.as_slice();
        let stride = image.stride as usize;
        let (mut xx, mut xy, mut yy) = (0i64, 0i64, 0i64);
        let mut count = 0;
        for y in (top.max(1)..bottom).step_by(2) {
            for x in (left.max(1)..right).step_by(2) {
                if count % 64 == 0 && expired(deadline) { return None; }
                let at = y * stride + x;
                let dx = i64::from(pixels[at + 1]) - i64::from(pixels[at - 1]);
                let dy = i64::from(pixels[at + stride]) - i64::from(pixels[at - stride]);
                xx += dx * dx;
                xy += dx * dy;
                yy += dy * dy;
                count += 1;
            }
        }
        let (a, b, c) = (xx as f64, xy as f64, yy as f64);
        let trace = a + c;
        if trace == 0. || 2. * (a - c).hypot(2. * b) < trace { return Some(0); }
        let angle = 0.5 * (2. * b).atan2(a - c);
        let bin = ((angle * 8. / std::f64::consts::PI).round() as i32).rem_euclid(8);
        Some(bin as u8 + 1)
    }

    /// Process at most 64 state-machine units under the original absolute deadline. Coherent nearby gradient cells flood together; sufficiently extended components admit expanded bounding cells, not barcode evidence.
    pub(super) fn advance(&mut self, image: MatrixImage<'_>, deadline: f64) -> RegionStep {
        for _ in 0..64 {
            if expired(deadline) { return RegionStep::Deadline; }
            match self.phase {
                Phase::Start => {
                    self.width = image.width.max(0) as usize;
                    self.height = image.height.max(0) as usize;
                    self.cell = self.width.max(self.height).div_ceil(SIDE).max(2);
                    self.columns = self.width.div_ceil(self.cell);
                    self.rows = self.height.div_ceil(self.cell);
                    self.cursor = 0;
                    self.sweep = 0;
                    self.head = 0;
                    self.tail = 0;
                    self.phase = Phase::Cells;
                }
                Phase::Cells => {
                    if self.cursor == self.columns * self.rows {
                        self.phase = Phase::Seeds;
                        continue;
                    }
                    let Some(direction) = self.direction(image, self.cursor, deadline) else {
                        return RegionStep::Deadline;
                    };
                    self.directions[self.cursor] = direction;
                    self.admitted[self.cursor] = 0;
                    self.cursor += 1;
                }
                Phase::Seeds => {
                    if self.sweep == self.columns * self.rows {
                        self.phase = Phase::Done;
                        continue;
                    }
                    let index = self.sweep;
                    self.sweep += 1;
                    let direction = self.directions[index];
                    if direction == 0 || direction & 128 != 0 { continue; }
                    self.directions[index] |= 128;
                    self.queue[0] = index as u32;
                    self.head = 0;
                    self.tail = 1;
                    let x = index % self.columns;
                    let y = index / self.columns;
                    self.bounds = [x, y, x + 1, y + 1];
                    const TANGENTS: [[i32; 2]; 8] = [
                        [0, 1], [-1, 2], [-1, 1], [-2, 1],
                        [-1, 0], [-2, -1], [-1, -1], [-1, -2],
                    ];
                    self.tangent = TANGENTS[usize::from(direction - 1)];
                    let projection = x as i32 * self.tangent[0] + y as i32 * self.tangent[1];
                    self.projected = [projection; 2];
                    self.phase = Phase::Flood;
                }
                Phase::Flood => {
                    if self.head == self.tail {
                        let extent = self.projected[1] - self.projected[0];
                        let unit = self.tangent[0] * self.tangent[0] + self.tangent[1] * self.tangent[1];
                        if self.tail >= 3 && extent * extent >= unit {
                            self.bounds[0] = self.bounds[0].saturating_sub(1);
                            self.bounds[1] = self.bounds[1].saturating_sub(1);
                            self.bounds[2] = (self.bounds[2] + 1).min(self.columns);
                            self.bounds[3] = (self.bounds[3] + 1).min(self.rows);
                            self.fill_row = self.bounds[1];
                            self.phase = Phase::Fill;
                        } else { self.phase = Phase::Seeds; }
                        continue;
                    }
                    let index = self.queue[self.head] as usize;
                    self.head += 1;
                    let direction = self.directions[index] & 15;
                    let x = index % self.columns;
                    let y = index / self.columns;
                    for ny in y.saturating_sub(2)..(y + 3).min(self.rows) {
                        for nx in x.saturating_sub(2)..(x + 3).min(self.columns) {
                            let next = ny * self.columns + nx;
                            let other = self.directions[next];
                            if other == 0 || other & 128 != 0 { continue; }
                            let difference = direction.abs_diff(other);
                            if difference > 1 && difference < 7 { continue; }
                            self.directions[next] |= 128;
                            self.queue[self.tail] = next as u32;
                            self.tail += 1;
                            self.bounds[0] = self.bounds[0].min(nx);
                            self.bounds[1] = self.bounds[1].min(ny);
                            self.bounds[2] = self.bounds[2].max(nx + 1);
                            self.bounds[3] = self.bounds[3].max(ny + 1);
                            let projection = nx as i32 * self.tangent[0] + ny as i32 * self.tangent[1];
                            self.projected[0] = self.projected[0].min(projection);
                            self.projected[1] = self.projected[1].max(projection);
                        }
                    }
                }
                Phase::Fill => {
                    if self.fill_row == self.bounds[3] { self.phase = Phase::Seeds; continue; }
                    let start = self.fill_row * self.columns;
                    self.admitted[start + self.bounds[0]..start + self.bounds[2]].fill(1);
                    self.fill_row += 1;
                }
                Phase::Done => return RegionStep::Complete,
            }
        }
        RegionStep::Progress
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::image::BarryGray;

    /// Borrow test pixels with explicit width, height and byte stride; no copy or padding synthesis is performed.
    fn image(pixels: &[u8], width: usize, height: usize, stride: usize) -> MatrixImage<'_> {
        MatrixImage { pixels: BarryGray::new(pixels), width: width as i64,
            height: height as i64, stride: stride as i64 }
    }

    /// Drive gradient preparation with an unlimited deadline while enforcing an explicit finite iteration bound.
    fn prepare(regions: &mut SourceRegions, image: MatrixImage<'_>) {
        for _ in 0..CAPACITY * 4 {
            match regions.advance(image, f64::INFINITY) {
                RegionStep::Complete => return,
                RegionStep::Progress => {}
                RegionStep::Deadline => panic!("unlimited gradient regions stopped"),
            }
        }
        panic!("bounded gradient preparation did not finish");
    }

    /// Render a rotated finite stripe field from physical coordinates, independent of gradient admission code.
    fn stripe(pixels: &mut [u8], width: usize, height: usize, stride: usize,
              center: [f64; 2], angle: f64, inverted: bool) {
        let (s, c) = angle.sin_cos();
        for y in 0..height {
            for x in 0..width {
                let dx = x as f64 + 0.5 - center[0];
                let dy = y as f64 + 0.5 - center[1];
                let u = dx * c + dy * s;
                let v = -dx * s + dy * c;
                if u.abs() < 32. && v.abs() < 40. {
                    let dark = u.rem_euclid(8.) < 4.;
                    pixels[y * stride + x] = if dark != inverted { 16 } else { 240 };
                }
            }
        }
    }

    /// Regression: physical stripe regions keep both axes slopes and polarities.
    #[test]
    fn physical_stripe_regions_keep_both_axes_slopes_and_polarities() {
        for quarter in 0..4 {
            for slope in [-0.37, 0., 0.37] {
                for inverted in [false, true] {
                    let angle = quarter as f64 * std::f64::consts::FRAC_PI_2 + slope;
                    let mut pixels = vec![240; 135 * 127 + 128];
                    stripe(&mut pixels, 128, 128, 135, [64., 64.], angle, inverted);
                    let mut regions = SourceRegions::new();
                    prepare(&mut regions, image(&pixels, 128, 128, 135));
                    let (s, c) = angle.sin_cos();
                    for u in [-24., -16., 0., 16., 24.] {
                        for v in [-28., 0., 28.] {
                            assert!(regions.contains([64. + u * c - v * s, 64. + u * s + v * c]),
                                "physical stripe edge omitted: angle={angle}, inverted={inverted}, u={u}, v={v}");
                        }
                    }
                    assert!(!regions.contains([2., 2.]));
                    assert!(!regions.contains([126., 126.]));
                }
            }
        }
    }

    /// Regression: separated bodies survive without admitting the gap.
    #[test]
    fn separated_bodies_survive_without_admitting_the_gap() {
        let mut pixels = vec![240; 199 * 111 + 192];
        stripe(&mut pixels, 192, 112, 199, [44., 56.], 0., false);
        stripe(&mut pixels, 192, 112, 199, [148., 56.], 0., true);
        let mut regions = SourceRegions::new();
        prepare(&mut regions, image(&pixels, 192, 112, 199));
        assert!(regions.contains([44., 56.]));
        assert!(regions.contains([148., 56.]));
        assert!(!regions.contains([96., 56.]));
    }

    /// Regression: expired and different size reuse cannot admit old pixels or padding.
    #[test]
    fn expired_and_different_size_reuse_cannot_admit_old_pixels_or_padding() {
        let mut regions = SourceRegions::new();
        let mut pixels = vec![240; 135 * 127 + 128];
        stripe(&mut pixels, 128, 128, 135, [64., 64.], 0.27, false);
        let source = image(&pixels, 128, 128, 135);
        assert!(matches!(regions.advance(source, f64::NEG_INFINITY), RegionStep::Deadline));
        prepare(&mut regions, source);
        assert!(regions.contains([64., 64.]));
        regions.reset();
        let mut small = vec![19; 40 * 16 + 33];
        for y in 0..17 { small[y * 40..y * 40 + 33].fill(128); }
        let source = image(&small, 33, 17, 40);
        assert!(matches!(regions.advance(source, f64::NAN), RegionStep::Deadline));
        prepare(&mut regions, source);
        for y in 0..17 { for x in 0..33 { assert!(!regions.contains([x as f64 + 0.5, y as f64 + 0.5])); } }
        assert!(!regions.contains([64., 64.]));
        regions.reset();
        for y in 0..17 { for x in 0..33 { small[y * 40 + x] = if (x + y) % 2 == 0 { 16 } else { 240 }; } }
        prepare(&mut regions, image(&small, 33, 17, 40));
        for y in 0..17 { for x in 0..33 { assert!(!regions.contains([x as f64 + 0.5, y as f64 + 0.5])); } }
    }

    /// Regression: actual wide leading bar associates both facings with its stripe region.
    #[test]
    fn actual_wide_leading_bar_associates_both_facings_with_its_stripe_region() {
        let mut pixels = vec![240; 103 * 63 + 96];
        let prefix = b"111111110101010001";
        for y in 8..56 {
            for (module, bit) in prefix.iter().enumerate() {
                if *bit == b'1' {
                    pixels[y * 103 + 16 + module * 3..y * 103 + 19 + module * 3].fill(16);
                }
            }
        }
        let mut regions = SourceRegions::new();
        prepare(&mut regions, image(&pixels, 96, 64, 103));
        for (point, direction) in [([16., 32.5], [1., 0.]), ([40., 32.5], [-1., 0.])] {
            assert!(regions.admits_bar(BarSeed {
                point, direction, width: 24., threshold: 128., inverted: false,
            }), "the same measured24pixel leading bar lost one physical facing");
        }
        assert!(!regions.admits_bar(BarSeed {
            point: [2., 32.5], direction: [1., 0.], width: 4., threshold: 128., inverted: false,
        }));
    }

    /// Regression: large pitch sparse parallel edges admit wide bars without a diagonal box.
    #[test]
    fn large_pitch_sparse_parallel_edges_admit_wide_bars_without_a_diagonal_box() {
        for transpose in [false, true] {
            for reverse in [false, true] {
                for inverted in [false, true] {
                    let (width, height) = if transpose { (192, 6144) } else { (6144, 192) };
                    let stride = width + 7;
                    let background = if inverted { 16 } else { 240 };
                    let mut pixels = vec![19; stride * (height - 1) + width];
                    let prefix = b"111111110101010001";
                    for y in 0..height {
                        for x in 0..width {
                            let (along, cross) = if transpose { (y, x) } else { (x, y) };
                            let along = if reverse { 6143 - along } else { along };
                            let dark = (16..176).contains(&cross) && along >= 2048
                                && prefix.get((along - 2048) / 45) == Some(&b'1');
                            pixels[y * stride + x] = if dark { if inverted { 240 } else { 16 } } else { background };
                        }
                    }
                    let mut regions = SourceRegions::new();
                    prepare(&mut regions, image(&pixels, width, height, stride));
                    let start = if reverse { 4096. } else { 2048. };
                    let facing = if reverse { -1. } else { 1. };
                    let axis = usize::from(transpose);
                    let mut point = [96.5; 2];
                    point[axis] = start;
                    let mut direction = [0.; 2];
                    direction[axis] = facing;
                    assert!(regions.admits_bar(BarSeed {
                        point, direction, width: 360., threshold: 128., inverted,
                    }), "wide actual first bar omitted: transpose={transpose}, reverse={reverse}, inverted={inverted}");
                    point[axis] += facing * 360.;
                    direction[axis] = -facing;
                    assert!(regions.admits_bar(BarSeed {
                        point, direction, width: 360., threshold: 128., inverted,
                    }));
                }
            }
        }
    }
}
