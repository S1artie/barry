// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Independent writer-only logical matrices for maintained public-API self-tests.
//!
//! Matrices were emitted by Zint 2.15.0, independently of Barry's reader, and
//! retained from the pinned writer fixture inventory. No reader output supplies
//! payload, layout, ECC, ECI, framing, or geometry truth. Writer provenance:
//! https://github.com/zint/zint/tree/4896136bdbebb1a0908a5cc419513efa5bf4bf70
//! These are encoded test outputs, not copied encoder code or lookup tables.
//! Rasterization uses independent X and row pitches and a known body rectangle.
use super::{decoding_json, require};
use barry::{
    Barcode, DecodeOptions, DecodingResult, LocalizationOptions, LocalizationStop, Pdf417Variant, Quad, Region,
    RegionDecoder, ScanOptions, Scanner,
};

struct Fixture {
    matrix: &'static [&'static str],
    bytes: &'static [u8],
    text: Option<&'static str>,
    variant: Pdf417Variant,
    columns: u16,
    parity: u16,
    level: Option<u8>,
    eci: Option<u32>,
    row_height: usize,
}

const FIXTURES: &[Fixture] = &[
    Fixture {
        matrix: &[
            "1111111101010100011110101011110000111101010011110001111010101111000011110101011110000111111101000101001",
            "1111111101010100011110101000010000110101111110111101011111101011000011111101010111000111111101000101001",
            "1111111101010100011101010111111000101110010011000001111000101111001010101000011110000111111101000101001",
            "1111111101010100010101111001111000111011110011001001100100111011110010101111001111000111111101000101001",
            "1111111101010100011010111000001000100011011111000101111101100010001011101011100110000111111101000101001",
            "1111111101010100011110101111010000110111110010001001100011001001111011110101111101100111111101000101001",
        ],
        bytes: &[65, 66, 67, 68],
        text: Some("ABCD"), variant: Pdf417Variant::Full,
        columns: 2, parity: 8, level: Some(2), eci: None,
        row_height: 3,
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
        bytes: &[65, 66, 67, 68],
        text: Some("ABCD"), variant: Pdf417Variant::Compact,
        columns: 2, parity: 8, level: Some(2), eci: None,
        row_height: 3,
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
        bytes: &[128, 129, 130, 131],
        text: None, variant: Pdf417Variant::Micro,
        columns: 1, parity: 7, level: None, eci: None,
        row_height: 2,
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
        bytes: &[65, 66, 67, 68, 69, 70, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57],
        text: Some("ABCDEF0123456789"), variant: Pdf417Variant::Micro,
        columns: 2, parity: 9, level: None, eci: None,
        row_height: 2,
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
        bytes: &[48, 48, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57],
        text: Some("00012345678901234567890123456789"), variant: Pdf417Variant::Full,
        columns: 3, parity: 8, level: Some(2), eci: None,
        row_height: 3,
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
        bytes: &[71, 114, 195, 188, 195, 159, 101],
        text: Some("Grüße"), variant: Pdf417Variant::Micro,
        columns: 3, parity: 14, level: None, eci: Some(26),
        row_height: 2,
    },
];

struct Image {
    pixels: Vec<u8>,
    width: usize,
    height: usize,
    body: Region,
}

/// Expand writer modules with independent horizontal/row pitch and a white margin.
fn raster(fixture: &Fixture) -> Image {
    let (x_pitch, row_pitch, margin) = (3, fixture.row_height * 3, 64);
    let columns = fixture.matrix[0].len();
    let width = columns * x_pitch + margin * 2;
    let height = fixture.matrix.len() * row_pitch + margin * 2;
    let mut pixels = vec![255; width * height];
    for (row, bits) in fixture.matrix.iter().enumerate() {
        for (column, bit) in bits.bytes().enumerate() {
            if bit == b'1' {
                let left = margin + column * x_pitch;
                for y in margin + row * row_pitch..margin + (row + 1) * row_pitch {
                    pixels[y * width + left..y * width + left + x_pitch].fill(0);
                }
            }
        }
    }
    let (right, bottom) = (width - margin, height - margin);
    Image {
        pixels,
        width,
        height,
        body: Region {
            left: margin as u32,
            top: margin as u32,
            right: right as u32,
            bottom: bottom as u32,
            corners: [
                margin as f64,
                margin as f64,
                right as f64,
                margin as f64,
                right as f64,
                bottom as f64,
                margin as f64,
                bottom as f64,
            ],
        },
    }
}

// Independent convex clipping against the fixture's axis-aligned body. Checking
// actual corners (not their AABB) catches inset, merged, or expanded polygons.
fn area(points: &[[f64; 2]]) -> f64 {
    if points.len() < 3 {
        return 0.0;
    }
    (0..points.len())
        .map(|i| {
            let a = points[i];
            let b = points[(i + 1) % points.len()];
            a[0] * b[1] - a[1] * b[0]
        })
        .sum::<f64>()
        .abs()
        * 0.5
}
/// Clip the detected polygon against the known body and compute pixel-area IoU.
fn body_iou(corners: &[f64; 8], body: &Region) -> f64 {
    let mut points: Vec<_> = corners.chunks_exact(2).map(|p| [p[0], p[1]]).collect();
    let actual_area = area(&points);
    for (axis, edge, lower) in [
        (0, body.left as f64, true),
        (0, body.right as f64, false),
        (1, body.top as f64, true),
        (1, body.bottom as f64, false),
    ] {
        let input = std::mem::take(&mut points);
        if input.is_empty() {
            return 0.0;
        }
        let mut previous = *input.last().unwrap();
        let inside = |point: [f64; 2]| {
            if lower {
                point[axis] >= edge
            } else {
                point[axis] <= edge
            }
        };
        for current in input {
            if inside(previous) != inside(current) {
                let t = (edge - previous[axis]) / (current[axis] - previous[axis]);
                points.push([
                    previous[0] + t * (current[0] - previous[0]),
                    previous[1] + t * (current[1] - previous[1]),
                ]);
            }
            if inside(current) {
                points.push(current);
            }
            previous = current;
        }
    }
    let intersection = area(&points);
    let truth_area = f64::from(body.right - body.left) * f64::from(body.bottom - body.top);
    intersection / (truth_area + actual_area - intersection)
}
/// Require convex finite corners and body overlap, not merely matching AABBs.
fn geometry(corners: &[f64; 8], image: &Image) -> Result<(), String> {
    Quad::from_corners(*corners).map_err(|e| e.to_string())?;
    require(
        body_iou(corners, &image.body) >= 0.80,
        "PDF417 body polygon IoU below .80",
    )
}
/// Compare exact binary/text, layout and correction evidence with independent truth.
fn barcode(barcode: &Barcode, fixture: &Fixture, image: &Image) -> Result<(), String> {
    let pdf = barcode
        .pdf417_info
        .as_ref()
        .ok_or("missing self-test PDF417 metadata")?;
    require(
        barcode.symbology == "PDF417"
            && barcode.text == fixture.text.unwrap_or("")
            && barcode.qr_info.is_none()
            && barcode.data_matrix_info.is_none()
            && barcode.votes == 1
            && barcode.scanlines == 0
            && barcode.fit_error.is_finite()
            && barcode.fit_error >= 0.0
            && pdf.payload_bytes.as_slice() == fixture.bytes
            && pdf.has_text == fixture.text.is_some()
            && pdf.variant == fixture.variant
            && pdf.rows as usize == fixture.matrix.len()
            && pdf.columns == fixture.columns
            && pdf.error_correction_level == fixture.level
            && pdf.error_correction_codewords == fixture.parity
            && pdf.corrected_codewords == 0
            && pdf.eci == fixture.eci
            && !pdf.reader_initialization
            && pdf.macro_info.is_none(),
        "PDF417 exact independent payload/type/layout/ECC/ECI",
    )?;
    let controls = if fixture.eci == Some(26) {
        vec![(0, 927, 26)]
    } else {
        vec![]
    };
    require(
        pdf.eci_controls == controls,
        "PDF417 independent ECI controls",
    )?;
    require(
        barcode.left < barcode.right
            && barcode.top < barcode.bottom
            && barcode.right <= image.width as u32
            && barcode.bottom <= image.height as u32,
        "PDF417 exclusive bounds",
    )?;
    geometry(&barcode.corners, image)
}
/// Check successful supplied decoding and its elapsed/execution transport evidence.
fn decoded(
    result: &DecodingResult,
    fixture: &Fixture,
    image: &Image,
    supplied: bool,
) -> Result<(), String> {
    require(
        result.complete
            && result.stop_reason == LocalizationStop::Complete
            && result.barcodes.len() == 1
            && (!supplied || result.localization_ms == 0.0),
        "PDF417 public decode completion/multiplicity",
    )?;
    barcode(&result.barcodes[0], fixture, image)
}

/// Exercise supplied full/Compact/Micro controls, reuse, and retained owned output.
/// Returns a diagnostic on the first contract mismatch, not a quality score.
pub(super) fn supplied() -> Result<(), String> {
    let mut decoder = RegionDecoder::try_new().map_err(|e| e.to_string())?;
    let mut retained = Vec::new();
    // Long numeric -> short full -> compact -> byte-only Micro -> text -> UTF-8.
    for index in [4, 0, 1, 2, 3, 5] {
        let fixture = &FIXTURES[index];
        let image = raster(fixture);
        let original = image.pixels.clone();
        let result = decoder
            .decode_regions_gray(
                &image.pixels,
                image.width as u32,
                image.height as u32,
                image.width,
                &[image.body.clone()], DecodeOptions { budget_ms: 0, symbologies: None },
            )
            .map_err(|e| e.to_string())?;
        decoded(&result, fixture, &image, true)?;
        let snapshot = result.barcodes.clone();
        // Padding is not readable image data; the last row is minimally sized.
        let stride = image.width + 7;
        let mut padded = vec![73; stride * (image.height - 1) + image.width];
        for y in 0..image.height {
            padded[y * stride..y * stride + image.width]
                .copy_from_slice(&image.pixels[y * image.width..(y + 1) * image.width]);
        }
        let repeated = decoder
            .decode_regions_gray(
                &padded,
                image.width as u32,
                image.height as u32,
                stride,
                &[image.body.clone()], DecodeOptions { budget_ms: 0, symbologies: None },
            )
            .map_err(|e| e.to_string())?;
        require(
            repeated.barcodes == snapshot,
            "PDF417 padded-stride decode changed",
        )?;
        let blank = vec![255; image.pixels.len()];
        let failed = decoder
            .decode_regions_gray(
                &blank,
                image.width as u32,
                image.height as u32,
                image.width,
                &[image.body.clone()], DecodeOptions { budget_ms: 0, symbologies: None },
            )
            .map_err(|e| e.to_string())?;
        require(
            failed.complete && failed.barcodes.is_empty() && failed.localization_ms == 0.0,
            "PDF417 failed supplied reuse retained old payload",
        )?;
        let success = decoder
            .decode_regions_gray(
                &image.pixels,
                image.width as u32,
                image.height as u32,
                image.width,
                &[image.body.clone()], DecodeOptions { budget_ms: 0, symbologies: None },
            )
            .map_err(|e| e.to_string())?;
        decoded(&success, fixture, &image, true)?;
        require(image.pixels == original, "PDF417 supplied mutated source")?;
        retained.push((result, snapshot));
    }
    let (pixels, region) = super::datamatrix_fixture(&super::DM_TEXT_ROWS, 10);
    let dm = decoder
        .decode_regions_gray(&pixels, 256, 192, 256, &[region], DecodeOptions { budget_ms: 0, symbologies: None })
        .map_err(|e| e.to_string())?;
    require(
        dm.barcodes.len() == 1
            && dm.barcodes[0].text == "DM"
            && dm.barcodes[0].data_matrix_info.is_some()
            && dm.barcodes[0].pdf417_info.is_none(),
        "PDF417 -> Data Matrix stale metadata",
    )?;
    decoding_json(&dm, 0.0)?;
    let image = raster(&FIXTURES[2]);
    let micro = decoder
        .decode_regions_gray(
            &image.pixels,
            image.width as u32,
            image.height as u32,
            image.width,
            &[image.body.clone()], DecodeOptions { budget_ms: 0, symbologies: None },
        )
        .map_err(|e| e.to_string())?;
    decoded(&micro, &FIXTURES[2], &image, true)?;
    let (pixels, region, text, _) = super::fixture(0);
    let linear = decoder
        .decode_regions_gray(&pixels, 640, 480, 640, &[region], DecodeOptions { budget_ms: 0, symbologies: None })
        .map_err(|e| e.to_string())?;
    require(
        linear.barcodes.len() == 1
            && linear.barcodes[0].text == text
            && linear.barcodes[0].pdf417_info.is_none()
            && linear.barcodes[0].data_matrix_info.is_none()
            && linear.barcodes[0].qr_info.is_none(),
        "MicroPDF417 -> linear stale metadata",
    )?;
    decoding_json(&linear, 0.0)?;
    let invalid = Region {
        left: 0,
        top: 0,
        right: 1,
        bottom: 1,
        corners: [0.0; 8],
    };
    require(
        decoder
            .decode_regions_gray(&[255], 1, 1, 1, &[invalid], DecodeOptions { budget_ms: 1, symbologies: None })
            .is_err(),
        "PDF417 owner validation bypass at 1ms",
    )?;
    let final_result = decoder
        .decode_regions_gray(
            &image.pixels,
            image.width as u32,
            image.height as u32,
            image.width,
            &[image.body.clone()], DecodeOptions { budget_ms: 0, symbologies: None },
        )
        .map_err(|e| e.to_string())?;
    decoded(&final_result, &FIXTURES[2], &image, true)?;
    drop(decoder);
    for (mut result, snapshot) in retained {
        require(
            result.barcodes == snapshot,
            "PDF417 retained output changed after reuse/drop",
        )?;
        result.barcodes[0]
            .pdf417_info
            .as_mut()
            .unwrap()
            .payload_bytes[0] ^= 1;
        require(
            result.barcodes[0].pdf417_info != snapshot[0].pdf417_info,
            "PDF417 returned payload is not independently owned",
        )?;
    }
    Ok(())
}

/// Composite nonwhite source pixels into an owned scene at a pixel offset.
fn paste(target: &mut [u8], width: usize, pixels: &[u8], source_width: usize, x: usize, y: usize) {
    for (row, data) in pixels.chunks_exact(source_width).enumerate() {
        for (column, &gray) in data.iter().enumerate() {
            if gray != 255 {
                target[(row + y) * width + x + column] = gray;
            }
        }
    }
}
/// Translate both body bounds and corners by the same pixel displacement.
fn shifted(body: &Region, x: u32, y: u32) -> Region {
    let mut result = body.clone();
    result.left += x;
    result.right += x;
    result.top += y;
    result.bottom += y;
    for point in result.corners.chunks_exact_mut(2) {
        point[0] += f64::from(x);
        point[1] += f64::from(y);
    }
    result
}

/// Exercise whole-image decoding or localization on independently composed scenes.
/// Retained snapshots are checked across subsequent operations on the same owner.
pub(super) fn whole(localize: bool) -> Result<(), String> {
    let mut scanner = Scanner::try_new().map_err(|e| e.to_string())?;
    let mut retained_decodes = Vec::new();
    let mut retained_regions = Vec::new();
    for index in [4, 0, 1, 2, 3, 5] {
        let fixture = &FIXTURES[index];
        let image = raster(fixture);
        let original = image.pixels.clone();
        if localize {
            let result = scanner
                .find_regions_gray(
                    &image.pixels,
                    image.width as u32,
                    image.height as u32,
                    image.width,
                    LocalizationOptions::default(),
                )
                .map_err(|e| e.to_string())?;
            require(
                result.complete
                    && result.stop_reason == LocalizationStop::Complete
                    && result
                        .regions
                        .iter()
                        .any(|region| body_iou(&region.corners, &image.body) >= 0.80),
                "PDF417 geometry-only completion/body geometry",
            )?;
            for region in &result.regions {
                Quad::from_corners(region.corners).map_err(|e| e.to_string())?;
            }
            let snapshot = result.regions.clone();
            retained_regions.push((result, snapshot));
        } else {
            let result = scanner
                .scan_gray(
                    &image.pixels,
                    image.width as u32,
                    image.height as u32,
                    image.width,
                    ScanOptions::default(),
                )
                .map_err(|e| e.to_string())?;
            decoded(&result, fixture, &image, false)?;
            let snapshot = result.barcodes.clone();
            retained_decodes.push((result, snapshot));
        }
        require(
            image.pixels == original,
            "PDF417 whole-image mutated source",
        )?;
    }
    // The scanner receives pixels only: legacy and PDF417 admission must coexist
    // in the same call, rather than depending on payload or supplied corners.
    let pdf = raster(&FIXTURES[0]);
    let (ean_pixels, ean_region, ean_text, _) = super::fixture(0);
    let (width, height) = (900, 640);
    let mut mixed = vec![255; width * height];
    paste(&mut mixed, width, &pdf.pixels, pdf.width, 0, 0);
    paste(&mut mixed, width, &ean_pixels, 640, 150, 240);
    let ean_body = shifted(&ean_region, 150, 240);
    if localize {
        let result = scanner
            .find_regions_gray(
                &mixed,
                width as u32,
                height as u32,
                width,
                LocalizationOptions::default(),
            )
            .map_err(|e| e.to_string())?;
        require(
            result.complete
                && result
                    .regions
                    .iter()
                    .any(|r| body_iou(&r.corners, &pdf.body) >= 0.80)
                && result
                    .regions
                    .iter()
                    .any(|r| body_iou(&r.corners, &ean_body) >= 0.80),
            "mixed legacy/PDF417 geometry-only localization",
        )?;
    } else {
        let result = scanner
            .scan_gray(
                &mixed,
                width as u32,
                height as u32,
                width,
                ScanOptions::default(),
            )
            .map_err(|e| e.to_string())?;
        require(
            result.complete && result.barcodes.len() == 2,
            "mixed legacy/PDF417 public scan multiplicity",
        )?;
        let found = result
            .barcodes
            .iter()
            .find(|b| b.symbology == "PDF417")
            .ok_or("mixed scan omitted PDF417")?;
        barcode(
            found,
            &FIXTURES[0],
            &Image {
                pixels: vec![],
                width,
                height,
                body: pdf.body.clone(),
            },
        )?;
        require(
            result.barcodes.iter().any(|b| {
                b.text == ean_text
                    && b.symbology == "EAN_UPC"
                    && b.ean_upc_info.as_ref().is_some_and(|info| info.subtype.as_str() == "EAN_13")
                    && b.pdf417_info.is_none()
                    && body_iou(&b.corners, &ean_body) >= 0.80
            }),
            "mixed scan omitted legacy or retained foreign PDF metadata",
        )?;
        decoding_json(&result, 0.0)?;
    }
    // Identical typed payloads at disjoint positions must not be text-deduped.
    let mut pair = vec![255; width * height];
    paste(&mut pair, width, &pdf.pixels, pdf.width, 0, 0);
    paste(&mut pair, width, &pdf.pixels, pdf.width, 420, 300);
    let second = shifted(&pdf.body, 420, 300);
    if localize {
        let result = scanner
            .find_regions_gray(
                &pair,
                width as u32,
                height as u32,
                width,
                LocalizationOptions::default(),
            )
            .map_err(|e| e.to_string())?;
        require(
            result.complete
                && result
                    .regions
                    .iter()
                    .any(|r| body_iou(&r.corners, &pdf.body) >= 0.80)
                && result
                    .regions
                    .iter()
                    .any(|r| body_iou(&r.corners, &second) >= 0.80),
            "separate equal-payload PDF417 geometry-only bodies",
        )?;
    } else {
        let result = scanner
            .scan_gray(
                &pair,
                width as u32,
                height as u32,
                width,
                ScanOptions::default(),
            )
            .map_err(|e| e.to_string())?;
        require(
            result.complete && result.barcodes.len() == 2,
            "equal-payload PDF417 public scan multiplicity",
        )?;
        for body in [&pdf.body, &second] {
            let found = result
                .barcodes
                .iter()
                .find(|b| body_iou(&b.corners, body) >= 0.80)
                .ok_or("separate PDF417 body missing")?;
            barcode(
                found,
                &FIXTURES[0],
                &Image {
                    pixels: vec![],
                    width,
                    height,
                    body: body.clone(),
                },
            )?;
        }
        decoding_json(&result, 0.0)?;
    }
    if localize {
        let empty = scanner
            .find_regions_gray(&[255; 35], 7, 5, 7, LocalizationOptions::default())
            .map_err(|e| e.to_string())?;
        require(
            empty.complete && empty.regions.is_empty(),
            "PDF417 localization stale reuse",
        )?;
    } else {
        let (pixels, _) = super::datamatrix_fixture(&super::DM_TEXT_ROWS, 10);
        let dm = scanner
            .scan_gray(&pixels, 256, 192, 256, ScanOptions::default())
            .map_err(|e| e.to_string())?;
        require(
            dm.complete
                && dm.barcodes.len() == 1
                && dm.barcodes[0].text == "DM"
                && dm.barcodes[0].pdf417_info.is_none(),
            "whole PDF417 -> Data Matrix metadata clearing",
        )?;
        decoding_json(&dm, 0.0)?;
        let empty = scanner
            .scan_gray(&[255; 35], 7, 5, 7, ScanOptions::default())
            .map_err(|e| e.to_string())?;
        require(
            empty.complete && empty.barcodes.is_empty(),
            "PDF417 scan stale reuse",
        )?;
    }
    drop(scanner);
    for (result, snapshot) in retained_decodes {
        require(
            result.barcodes == snapshot,
            "PDF417 scan snapshots changed after shortening/reuse/drop",
        )?;
    }
    for (result, snapshot) in retained_regions {
        require(
            result.regions == snapshot,
            "PDF417 localization snapshots changed after reuse/drop",
        )?;
    }
    Ok(())
}
