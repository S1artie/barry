// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors.
//! Test rasters preserve explicit byte stride and omit final-row padding. Literal independent writer matrices and binary payload expectations keep source localization tests independent of production encoding/correction.
//! Independent pinned Zint 2.15.0 writer pixels and existing Segno/ISO fixtures.
//! Test-only rendering never consults production codeword, correction or payload code.
use crate::{Pdf417Variant, Region};

/// Independent pinned writer matrix and exact byte/metadata expectations; borrowed tables have static lifetime.
pub(crate) struct Fixture {
    /// Static rows of text bits: each ASCII 0/1 describes a white/black module, including structural framing.
    pub matrix: &'static [&'static str],
    /// Exact binary payload bytes; not necessarily UTF-8 text.
    pub payload: &'static [u8],
    /// Number of logical barcode rows in the independent writer fixture.
    pub rows: u16,
    /// Number of data codeword columns per logical row.
    pub columns: u16,
    /// Physical row height in horizontal module units for fixture rendering.
    pub row_height: usize,
    /// Writer-selected Full, Compact or Micro framing/layout family.
    pub variant: Pdf417Variant,
    /// Full/Compact error-correction level; None for Micro layouts with catalogue-derived correction size.
    pub ecc: Option<u8>,
    /// Expected number of error-correction codewords, not byte count.
    pub check_words: u16,
    /// Expected ECI assignment; None means no ECI is expected.
    pub eci: Option<u32>,
}
/// Independent writer vectors spanning Full, Compact and Micro, binary payloads and ECI metadata.
pub(crate) static VECTORS: &[Fixture] = &[
    Fixture {
        matrix: &[
            "1111111101010100011110101011110000111101010011110001111010101111000011110101011110000111111101000101001",
            "1111111101010100011110101000010000110101111110111101011111101011000011111101010111000111111101000101001",
            "1111111101010100011101010111111000101110010011000001111000101111001010101000011110000111111101000101001",
            "1111111101010100010101111001111000111011110011001001100100111011110010101111001111000111111101000101001",
            "1111111101010100011010111000001000100011011111000101111101100010001011101011100110000111111101000101001",
            "1111111101010100011110101111010000110111110010001001100011001001111011110101111101100111111101000101001",
        ],
        payload: &[65, 66, 67, 68], rows: 6, columns: 2, row_height: 3,
        variant: Pdf417Variant::Full, ecc: Some(2), check_words: 8, eci: None,
    },
    Fixture {
        matrix: &[
            "111111110101010001111010101111000011110101001111000111101010111100001",
            "111111110101010001111010100001000011010111111011110101111110101100001",
            "111111110101010001110101011111100010111001001100000111100010111100101",
            "111111110101010001010111100111100011101111001100100110010011101111001",
            "111111110101010001101011100000100010001101111100010111110110001000101",
            "111111110101010001111010111101000011011111001000100110001100100111101",
        ],
        payload: &[65, 66, 67, 68], rows: 6, columns: 2, row_height: 3,
        variant: Pdf417Variant::Compact, ecc: Some(2), check_words: 8, eci: None,
    },
    Fixture {
        matrix: &[
            "11101110101101111110101110011101110101",
            "11100110101010000001001111011100110101",
            "11110110101110100000100111011110110101",
            "11110010101110100011010000011110010101",
            "11100010101110010101111110011100010101",
            "11000010101000011000110010011000010101",
            "11000110101011111101011000011000110101",
            "11000100101000111101000001011000100101",
            "11100100101010000001000001011100100101",
            "11110100101100001011100100011110100101",
            "11110101101010010000111100011110101101",
            "11110101001010111101111000011110101001",
            "11100101001001001111100011011100101001",
            "11101101001001111100001101011101101001",
        ],
        payload: &[128, 129, 130, 131], rows: 14, columns: 1, row_height: 2,
        variant: Pdf417Variant::Micro, ecc: None, check_words: 7, eci: None,
    },
    Fixture {
        matrix: &[
            "1100100010100001100011001001111010101111000011100110101",
            "1110100010110101111110111101111101000100110011110110101",
            "1110110010100001111000101001101011011111100011110010101",
            "1100110010110011100001101001101000110111000011100010101",
            "1101110010111101101100000101011111101011000011000010101",
            "1101111010110001111100100101100011111001001011000110101",
            "1100111010100001100011001001111011010111000011000100101",
            "1110111010100010001111101101110110001110100011100100101",
            "1110011010111001110010111101011110100001000011110100101",
            "1111011010111110011101011101111011100110111011110101101",
            "1111001010101000001111000101111101000100011011110101001",
        ],
        payload: &[65, 66, 67, 68, 69, 70, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57], rows: 11, columns: 2, row_height: 2,
        variant: Pdf417Variant::Micro, ecc: None, check_words: 9, eci: None,
    },
    Fixture {
        matrix: &[
            "111111110101010001111101010111110011101011011110000100111101111010001110110001001100011111010101111100111111101000101001",
            "111111110101010001111101010001100011100111011110010110110111100100001011111000100111011110101001000000111111101000101001",
            "111111110101010001010100111100000010011000100111000100110010000111001001101000000111011010100011111000111111101000101001",
            "111111110101010001101011110011111011000110101000000101100011110111001101100010010000011010111100111110111111101000101001",
            "111111110101010001101011100001000011110110110000010101110100001111101111011100111010011110101110011100111111101000101001",
            "111111110101010001111101011110110010000001100101110100011100010011001111011011111010011110101111000010111111101000101001",
            "111111110101010001110100111011111011010010001100000111000111000101001010001100001100011101001110111110111111101000101001",
        ],
        payload: &[48, 48, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57], rows: 7, columns: 3, row_height: 3,
        variant: Pdf417Variant::Full, ecc: Some(2), check_words: 8, eci: None,
    },
    Fixture {
        matrix: &[
            "1100111010110001110001100101000010110111010111001111101000001000010001011001110101",
            "1110111010101001111110111001000010010100110000111110101111001100110001011101110101",
            "1110011010110010001011111001000011010100010110001111101111101000111010011100110101",
            "1111011010100001100011001001000111010100101111011110001001101100010000011110110101",
            "1111001010101101111100100001000110010111100110011000101111001011000110011110010101",
            "1110001010110001111101010001000100010110011111001010001101011111100100011100010101",
            "1100001010111010110011110001001100010111101101100111101011011111001111011000010101",
            "1100011010110101111101110001001110010110100011100010001111011101110001011000110101",
        ],
        payload: &[71, 114, 195, 188, 195, 159, 101], rows: 8, columns: 3, row_height: 2,
        variant: Pdf417Variant::Micro, ecc: None, check_words: 14, eci: Some(26),
    },
    // Independent writer --dump fixture already staged in frontend_tests:
    // the catalogued 4x4 Micro layout has eight correction codewords.
    Fixture {
        matrix: &[
            "110100111011011111101011100111101000100001001001110110101111110101100001011111101011000011010010001",
            "110100110011000111110010010110001111100100101001110100110001111100100101100011111001001011010110001",
            "110100010011100111100110010111001010001110001001100100111011100010001001001000010010000011010111001",
            "110100011010010000111101000100101111100001101001100110111001100111000101101101111001000011010111101",
        ],
        payload: &[128], rows: 4, columns: 4, row_height: 2,
        variant: Pdf417Variant::Micro, ecc: None, check_words: 8, eci: None,
    },
];

/// Test grayscale pixel storage with explicit dimensions and byte stride, including poisoned non-image padding.
pub(crate) struct Raster {
    /// Grayscale bytes; only width pixels per row are image data and the final row has no trailing padding.
    pub pixels: Vec<u8>,
    /// Measured run width in pixels; test raster widths count valid grayscale pixels, not stride padding.
    pub width: u32,
    /// Number of valid pixel rows.
    pub height: u32,
    /// Byte offset between row starts; exceeds width in the padded regression raster.
    pub stride: usize,
}
impl Raster {
    /// Allocate a white test raster with 13 poisoned padding bytes per non-final row; dimensions must be positive.
    pub fn new(width: u32, height: u32) -> Self {
        let stride = width as usize + 13;
        // No padding after the final row; padding elsewhere is deliberately black.
        let mut pixels = vec![0; stride * (height as usize - 1) + width as usize];
        for row in pixels.chunks_mut(stride) {
            row[..width as usize].fill(255);
        }
        Self {
            pixels,
            width,
            height,
            stride,
        }
    }
    /// Fill an in-bounds half-open pixel rectangle; value is a grayscale byte and row padding is untouched.
    pub fn fill(&mut self, left: usize, top: usize, right: usize, bottom: usize, value: u8) {
        assert!(right <= self.width as usize && bottom <= self.height as usize);
        for y in top..bottom {
            self.pixels[y * self.stride + left..y * self.stride + right].fill(value);
        }
    }
    /// Render a pinned writer fixture at three-pixel module pitch and return its original-image body rectangle.
    pub fn pdf(&mut self, index: usize, left: usize, top: usize) -> Region {
        let f = &VECTORS[index];
        let x_pitch = 3;
        let row_pitch = f.row_height * x_pitch;
        for (y, row) in f.matrix.iter().enumerate() {
            for (x, bit) in row.bytes().enumerate() {
                if bit == b'1' {
                    self.fill(
                        left + x * x_pitch,
                        top + y * row_pitch,
                        left + (x + 1) * x_pitch,
                        top + (y + 1) * row_pitch,
                        0,
                    );
                }
            }
        }
        rectangle(
            left,
            top,
            left + f.matrix[0].len() * x_pitch,
            top + f.rows as usize * row_pitch,
        )
    }
    /// Render the independent EAN-8 digit pattern for 96385074 and return its body rectangle.
    pub fn ean8(&mut self, left: usize, top: usize) -> Region {
        // ISO EAN-8 digit patterns: 9638 | 5074, including its check digit.
        const L: [&str; 10] = [
            "0001101", "0011001", "0010011", "0111101", "0100011", "0110001", "0101111", "0111011",
            "0110111", "0001011",
        ];
        let mut bits = String::from("101");
        for d in [9, 6, 3, 8] {
            bits.push_str(L[d]);
        }
        bits.push_str("01010");
        for d in [5, 0, 7, 4] {
            for bit in L[d].bytes() {
                bits.push(if bit == b'0' { '1' } else { '0' });
            }
        }
        bits.push_str("101");
        for (x, bit) in bits.bytes().enumerate() {
            if bit == b'1' {
                self.fill(left + x * 3, top, left + (x + 1) * 3, top + 120, 0);
            }
        }
        rectangle(left, top, left + bits.len() * 3, top + 120)
    }
    /// Render the pinned Segno QR fixture for 000123456789 and return its body rectangle.
    pub fn qr(&mut self, left: usize, top: usize) -> Region {
        // Existing independent Segno v1-L/mask1 writer fixture, "000123456789".
        const HEX: &str = "fefbfc16d06e9cbb74b5dba8aec15107faafe01e00e6ff9d8d001aa08e2091c3ba25805b33f976f05ecfba1ffdd2012eb0bf05d2efee2f80";
        for (n, digit) in HEX.chars().enumerate() {
            let value = digit.to_digit(16).unwrap();
            for bit in 0..4 {
                let i = n * 4 + bit;
                if i < 441 && value & (1 << (3 - bit)) != 0 {
                    let (x, y) = (i % 21, i / 21);
                    self.fill(
                        left + x * 5,
                        top + y * 5,
                        left + (x + 1) * 5,
                        top + (y + 1) * 5,
                        0,
                    );
                }
            }
        }
        rectangle(left, top, left + 105, top + 105)
    }
    /// Render the pinned 10x10 ECC200 fixture for binary bytes DM and return its body rectangle.
    pub fn datamatrix(&mut self, left: usize, top: usize) -> Region {
        // Existing independent Zint ECC200 10x10 text fixture, bytes 44 4d ("DM").
        const ROWS: [u16; 10] = [
            0xAA8, 0xA5C, 0x988, 0xE8C, 0x900, 0xC74, 0x9A8, 0xF54, 0x838, 0xFFC,
        ];
        for (y, row) in ROWS.into_iter().enumerate() {
            for x in 0..10 {
                if row & (1 << (11 - x)) != 0 {
                    self.fill(
                        left + x * 6,
                        top + y * 6,
                        left + (x + 1) * 6,
                        top + (y + 1) * 6,
                        0,
                    );
                }
            }
        }
        rectangle(left, top, left + 60, top + 60)
    }
}
/// Construct a pixel-coordinate region from half-open axis-aligned bounds for test expectations.
pub(crate) fn rectangle(left: usize, top: usize, right: usize, bottom: usize) -> Region {
    Region {
        left: left as u32,
        top: top as u32,
        right: right as u32,
        bottom: bottom as u32,
        corners: [
            left as f64,
            top as f64,
            right as f64,
            top as f64,
            right as f64,
            bottom as f64,
            left as f64,
            bottom as f64,
        ],
    }
}
/// Render a pinned writer fixture at three-pixel module pitch and return its original-image body rectangle.
pub(crate) fn pdf(index: usize) -> (Raster, Region) {
    let mut image = Raster::new(640, 480);
    let region = image.pdf(index, 96, 160);
    (image, region)
}
/// Render the independent EAN-8 digit pattern for 96385074 and return its body rectangle.
pub(crate) fn ean8() -> (Raster, Region) {
    let mut image = Raster::new(640, 480);
    let region = image.ean8(220, 180);
    (image, region)
}
/// Independently clip a candidate quadrilateral against a writer rectangle and compute intersection-over-union, detecting slanted geometry errors.
pub(crate) fn body_iou(a: &[f64; 8], b: &Region) -> f64 {
    // Independent convex clipping against the axis-aligned writer body; unlike
    // bounding-box overlap this catches rotated or slanted incorrect quads.
    /// Compute signed polygon area for the independent geometry comparison.
    fn area(points: &[[f64; 2]]) -> f64 {
        if points.len() < 3 {
            return 0.;
        }
        points
            .iter()
            .zip(points.iter().cycle().skip(1))
            .take(points.len())
            .map(|(a, b)| a[0] * b[1] - a[1] * b[0])
            .sum::<f64>()
            .abs()
            * 0.5
    }
    let mut polygon: Vec<[f64; 2]> = a.chunks_exact(2).map(|p| [p[0], p[1]]).collect();
    let original_area = area(&polygon);
    for (axis, bound, lower) in [
        (0, b.left as f64, true),
        (0, b.right as f64, false),
        (1, b.top as f64, true),
        (1, b.bottom as f64, false),
    ] {
        let mut clipped = Vec::new();
        if polygon.is_empty() {
            return 0.;
        }
        let mut previous = *polygon.last().unwrap();
        let inside = |p: [f64; 2]| {
            if lower {
                p[axis] >= bound
            } else {
                p[axis] <= bound
            }
        };
        for &current in &polygon {
            if inside(previous) != inside(current) {
                let t = (bound - previous[axis]) / (current[axis] - previous[axis]);
                clipped.push([
                    previous[0] + t * (current[0] - previous[0]),
                    previous[1] + t * (current[1] - previous[1]),
                ]);
            }
            if inside(current) {
                clipped.push(current);
            }
            previous = current;
        }
        polygon = clipped;
    }
    let intersection = area(&polygon);
    intersection / (original_area + ((b.right - b.left) * (b.bottom - b.top)) as f64 - intersection)
}
