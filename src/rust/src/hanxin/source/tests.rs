// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

use crate::image::BarryGray;
use super::{Frontend, Map, MatrixImage, Point, Progress, Sampler, flatten, points, quad_distance};

// Matrix output (not writer code) of Zint test_encode case 0, "1234":
// https://github.com/zint/zint/blob/4896136bdbebb1a0908a5cc419513efa5bf4bf70/backend/tests/test_hanxin.c#L404-L429
const N: usize = 23;
const MODULES: [&[u8; N]; N] = [
    b"11111110101011001111111", b"10000000000000100000001", b"10111110111011101111101",
    b"10100000010111100000101", b"10101110011101101110101", b"10101110000101001110101",
    b"10101110111001101110101", b"00000000100000000000000", b"00010101101110000000000",
    b"01010110110001011011101", b"00100011000100100100101", b"01110111111110001000111",
    b"01001001110000001001000", b"00100101001111110010000", b"00000000011110110101000",
    b"00000000001011100000000", b"11111110110111101110101", b"00000010011010001110101",
    b"11111010101101001110101", b"00001010100111000000101", b"11101010111001101111101",
    b"11101010111111000000001", b"11101010000100101111111",
];
const W: usize = 250;
const H: usize = 240;
const STRIDE: usize = W + 13;
const DEADLINE: f64 = f64::INFINITY;

fn image(bytes: &[u8]) -> MatrixImage<'_> {
    // The final row deliberately has no padding after its last valid pixel.
    MatrixImage { pixels: BarryGray::new(bytes), width: W as i64, height: H as i64, stride: STRIDE as i64 }
}

#[test]
fn bilinear_reads_pixel_centers_and_clamps_to_final_row_without_padding() {
    let bytes = [16, 48, 80, 255, 255, 112, 144, 176];
    let image = MatrixImage { pixels: BarryGray::new(&bytes), width: 3, height: 2, stride: 5 };
    let view = super::View::new(image, None);
    assert_eq!(view.sample([0.75, 0.875]), Some(60.));
    assert_eq!(view.sample([1.25, 1.25]), Some(112.));
    assert_eq!(view.sample([0.0, 0.0]), Some(16.));
    assert_eq!(view.sample([2.99, 1.99]), Some(176.));
    assert_eq!(view.sample([2.99, 1.]), Some(128.));
    for outside in [[3., 1.], [1., 2.], [-0.01, 0.], [0., f64::NAN]] {
        assert_eq!(view.sample(outside), None);
    }
    let single = MatrixImage { pixels: BarryGray::new(&bytes[..1]), width: 1, height: 1, stride: 5 };
    assert_eq!(super::View::new(single, None).sample([0.9, 0.9]), Some(16.));
}

fn render(quad: [Point; 4], inverted: bool, keep: impl Fn(usize, usize) -> bool) -> Vec<u8> {
    let [a, b, c, d, e, f, g, h, _] = Map::new(quad, DEADLINE).unwrap().0;
    let mut bytes = vec![0; (H - 1) * STRIDE + W];
    for y in 0..H {
        for x in 0..W {
            let mut coverage = 0;
            for (sx, sy) in [(0.23, 0.25), (0.25, 0.76), (0.74, 0.23), (0.76, 0.74)] {
                let (x, y) = (x as f64 + sx, y as f64 + sy);
                let (a, b, d, e) = (a - x * g, b - x * h, d - y * g, e - y * h);
                let determinant = a * e - b * d;
                let (x, y) = (x - c, y - f);
                let (col, row) = ((e * x - b * y) / determinant, (a * y - d * x) / determinant);
                if (0. ..1.).contains(&col) && (0. ..1.).contains(&row) {
                    let (row, col) = ((row * N as f64) as usize, (col * N as f64) as usize);
                    coverage += u8::from(keep(row, col) && MODULES[row][col] == b'1');
                }
            }
            let light = 230 - (x / 20) as u8 + (y / 24) as u8;
            let gray = light - 50 * coverage;
            bytes[y * STRIDE + x] = if inverted { 255 - gray } else { gray };
        }
    }
    bytes
}

const BODY: [Point; 4] = [[119., 40.], [204., 112.], [123., 209.], [37., 125.]];

fn finish(front: &mut Frontend, image: MatrixImage<'_>) {
    loop {
        match front.advance(image, DEADLINE, DEADLINE) {
            Progress::Done => break,
            Progress::Pending => (),
            other => panic!("unexpected source termination: {other:?}"),
        }
    }
}

#[test]
fn projective_source_orients_rotated_inverted_grid_and_returns_body_not_quiet_zone() {
    let mut front = Frontend::new();
    let mut sampler = Sampler::new();
    for (phase, inverted) in [(0, false), (1, true)] {
        front.reset();
        let quad = std::array::from_fn(|i| BODY[(i + phase) % 4]);
        let bytes = render(quad, inverted, |_, _| true);
        let image = image(&bytes);
        finish(&mut front, image);
        assert_eq!(front.count(), 1, "phase {phase}, inverted {inverted}");
        let candidate = front.candidate(0);
        assert_eq!(candidate.size(), N);
        assert_eq!(candidate.symbol.mask, 2);
        assert_eq!(candidate.inverted(), inverted);
        assert!(quad_distance(points(candidate.corners), quad) < 16.);
        let cells = sampler.prepare(image, candidate, DEADLINE).unwrap();
        for row in 0..N {
            assert!(cells[row * N..(row + 1) * N].iter().zip(MODULES[row]).all(|(&x, &y)| x == y - b'0'));
        }
    }
}

#[test]
fn supplied_search_rejects_outside_halo_and_missing_finders_but_not_erased_payload() {
    let mut front = Frontend::new();
    let structural_only = render(BODY, false, |r, c| (r < 9 || r + 9 >= N) && (c < 9 || c + 9 >= N));
    let wrong = [22., 211., 206., 41., 219., 52., 37., 225.];
    assert!(front.supplied(image(&structural_only), &wrong, DEADLINE).is_none());
    let corners = flatten(BODY);
    let candidate = front.supplied(image(&structural_only), &corners, DEADLINE).unwrap();
    assert!(quad_distance(points(candidate.corners), BODY) < 16.);

    let no_lower_finders = render(BODY, false, |r, c| r < N - 7 || (7..N - 7).contains(&c));
    assert!(front.supplied(image(&no_lower_finders), &corners, DEADLINE).is_none());
    assert_eq!(front.count(), 0);
    assert_eq!(front.advance(image(&structural_only), DEADLINE, DEADLINE), Progress::Done);

    front.reset();
    assert_eq!(front.advance(image(&structural_only), f64::NEG_INFINITY, DEADLINE), Progress::Deadline);
    assert_eq!(front.count(), 0);
    front.reset();
    finish(&mut front, image(&structural_only));
    assert_eq!(front.count(), 1);
}
