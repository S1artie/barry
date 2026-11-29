// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

use crate::execution::MatrixImage;
use crate::image::BarryGray;

use super::source::{Decoder, Frontend, Progress};
use super::tests::Grid;

const FOREVER: f64 = f64::INFINITY;

struct Frame {
    width: usize,
    height: usize,
    stride: usize,
    bytes: Vec<u8>,
}

impl Frame {
    fn new(width: usize, height: usize) -> Self {
        let stride = width + 9;
        Self { width, height, stride, bytes: vec![203; stride * (height - 1) + width] }
    }

    fn view(&self) -> MatrixImage<'_> {
        MatrixImage { pixels: BarryGray::new(&self.bytes), width: self.width as i64,
                      height: self.height as i64, stride: self.stride as i64 }
    }

    fn paint(&mut self, grid: &Grid, center: [f64; 2], pitch: f64, angle: f64,
             projective: bool, inverted: bool, mirrored: bool) -> [f64; 8] {
        // Generate a known original-pixel projection independently of the fit.
        let [cx, cy] = center;
        let (s, c) = angle.to_radians().sin_cos();
        let mirror = if mirrored { -1. } else { 1. };
        let a = mirror * pitch * c;
        let b = -pitch * s;
        let d = mirror * pitch * s;
        let e = pitch * c;
        let (g, h) = if projective { (0.00049, -0.00071) } else { (0., 0.) };
        let radius = grid.side as f64 / 2.;
        let mut corners = [0.; 8];
        for (i, (u, v)) in [(-radius, -radius), (radius, -radius),
                            (radius, radius), (-radius, radius)].into_iter().enumerate() {
            let w = 1. + g * u + h * v;
            corners[2 * i] = cx + (a * u + b * v) / w;
            corners[2 * i + 1] = cy + (d * u + e * v) / w;
        }
        for y in 0..self.height {
            for x in 0..self.width {
                let px = x as f64 + 0.5 - cx;
                let py = y as f64 + 0.5 - cy;
                let (a, b, d, e) = (a - g * px, b - h * px, d - g * py, e - h * py);
                let det = a * e - b * d;
                let u = (px * e - py * b) / det + radius;
                let v = (py * a - px * d) / det + radius;
                if !(0.0..grid.side as f64).contains(&u) || !(0.0..grid.side as f64).contains(&v) { continue; }
                let bit = grid.cells[v as usize * grid.side + u as usize] == 1;
                self.bytes[y * self.stride + x] = if bit == inverted { 232 } else { 26 };
            }
        }
        crate::canonical_corners(&corners).unwrap()
    }
}

fn find(frontend: &mut Frontend, frame: &Frame) {
    frontend.reset();
    for i in 0..=200 {
        match frontend.advance(frame.view(), FOREVER, FOREVER) {
            Progress::Done if i > 0 || frame.width * frame.height < 16_384 => return,
            Progress::Pending => (),
            progress => panic!("unexpected source outcome {progress:?}"),
        }
    }
    panic!("source search did not finish");
}

fn corners_near(actual: [f64; 8], expected: [f64; 8], max: f64) {
    let error = (0..4).map(|start| {
        (0..4).map(|i| {
            let j = 2 * ((i + start) % 4);
            (actual[2 * i] - expected[j]).hypot(actual[2 * i + 1] - expected[j + 1])
        }).fold(0., f64::max)
    }).fold(f64::INFINITY, f64::min);
    assert!(error <= max, "{error} > {max}: {actual:?} vs. {expected:?}");
}

#[test]
fn finds_and_reads_original_pixels_in_both_polarities_and_projection() {
    let mut source = Frontend::new();
    let mut decode = Decoder::new();
    for (name, angle, invert, mirror, projective) in [
        ("compact-text", 0., false, false, false),
        ("compact-binary", 90., true, false, false),
        ("compact-binary", 29., false, true, true),
        ("full-9", -23., false, false, true),
        ("full-32", 17., false, false, true),
    ] {
        let grid = Grid::named(name);
        let size = if grid.side > 100 { 900 } else if grid.side > 25 { 510 } else { 202 };
        let mut frame = Frame::new(size, size - 2);
        let pitch = if grid.side > 100 { 3.9 } else if grid.side > 25 { 6.3 } else { 7.4 };
        let expected = frame.paint(&grid, [size as f64 * 0.5 - 0.1, size as f64 * 0.5 + 1.25],
                                   pitch, angle, projective, invert, mirror);
        find(&mut source, &frame);
        assert_eq!(source.count(), 1, "{name}");
        let found = source.candidate(0);
        assert_eq!(found.mode.side(), grid.side, "{name}");
        corners_near(found.corners, expected, 0.045 * pitch * grid.side as f64);
        assert!(decode.decode(frame.view(), found, FOREVER).is_some(), "scan {name}");
        let expected_bytes = if name.ends_with("binary") { b"\0\xffA\0".to_vec() }
            else if name == "full-32" { b"\0\xffA\0".repeat(192) } else { b"BARRY42".to_vec() };
        assert_eq!(decode.grid.payload.bytes, expected_bytes, "{name}");
        let supplied = decode.supplied(frame.view(), &expected, FOREVER).expect("bounded supplied fit");
        assert!(decode.decode(frame.view(), supplied, FOREVER).is_some(), "supplied {name}");
        assert_eq!(decode.grid.payload.bytes, expected_bytes, "supplied {name}");
    }
}

#[test]
fn localization_keeps_the_body_without_admitting_invalid_payload_or_art() {
    let mut source = Frontend::new();
    let mut decode = Decoder::new();
    let mut frame = Frame::new(340, 180);
    let damaged = Grid::named("beyond-radius");
    let expected = frame.paint(&damaged, [85.25, 90.5], 8., 0., false, false, false);
    frame.paint(&Grid::named("rune"), [249.5, 84.], 7., 0., false, false, false);
    frame.paint(&Grid::named("art"), [250., 153.], 3., 0., false, false, false);
    assert_eq!(source.advance(frame.view(), FOREVER, 0.), Progress::Pending);
    assert_eq!(source.count(), 0);
    assert_eq!(source.advance(frame.view(), 0., 0.), Progress::Deadline);
    find(&mut source, &frame);
    assert_eq!(source.count(), 1);
    let found = source.candidate(0);
    corners_near(found.corners, expected, 4.);
    assert_eq!(decode.decode(frame.view(), found, FOREVER), None);
    let supplied = decode.supplied(frame.view(), &expected, FOREVER).unwrap();
    assert_eq!(decode.decode(frame.view(), supplied, FOREVER), None);
    let empty = [200., 12., 320., 12., 320., 38., 200., 38.];
    assert!(decode.supplied(frame.view(), &empty, FOREVER).is_none());
}

#[test]
fn identical_payloads_in_distinct_bodies_are_not_merged() {
    let mut source = Frontend::new();
    let mut decode = Decoder::new();
    let grid = Grid::named("compact-text");
    let mut frame = Frame::new(340, 180);
    let left = frame.paint(&grid, [83., 89.], 8., 0., false, false, false);
    let right = frame.paint(&grid, [253., 90.], 8., 0., false, false, false);
    find(&mut source, &frame);
    assert_eq!(source.count(), 2);
    for (i, expected) in [left, right].into_iter().enumerate() {
        let candidate = source.candidate(i);
        corners_near(candidate.corners, expected, 5.);
        assert_eq!(decode.decode(frame.view(), candidate, FOREVER), Some(0));
        assert_eq!(decode.grid.payload.bytes, b"BARRY42");
    }
}

fn formats() -> crate::SymbologySet {
    let aztec = crate::SymbologySet::EMPTY.with(crate::Symbology::Aztec);
    assert_eq!(aztec.bits(), 0x2000);
    aztec
}

fn supplied_region(corners: [f64; 8]) -> crate::Region {
    crate::Region { corners, left: 0, top: 0, right: 0, bottom: 0 }
}

#[test]
fn public_format_selection_and_detached_results_cover_both_variants() {
    use crate::{DecodeOptions, LocalizationOptions, RegionDecoder, ScanOptions, Scanner, SymbologySet};
    let mut scanner = Scanner::new();
    let mut decoder = RegionDecoder::new();
    assert!(SymbologySet::from_bits(0x61e70).is_none()); // retired top-level MicroPDF417
    let earlier = SymbologySet::from_bits(0x60e70).unwrap();
    assert!(!earlier.has_aztec());
    assert!(SymbologySet::from_bits(0x100000).is_none());
    let mut long_record = None;
    for (name, payload, compact, layers, text) in [
        ("full-32", b"\0\xffA\0".repeat(192), false, 32, None),
        ("compact-binary", b"\0\xffA\0".to_vec(), true, 1, None),
        ("utf8", b"\xc3\xa9".to_vec(), true, 1, Some("é")),
        ("compact-text", b"BARRY42".to_vec(), true, 1, Some("BARRY42")),
    ] {
        let grid = Grid::named(name);
        let size = if grid.side > 100 { 700 } else { 168 };
        let mut frame = Frame::new(size, size);
        let pitch = if grid.side > 100 { 4. } else { 8. };
        let corners = frame.paint(&grid, [size as f64 * 0.5; 2], pitch, 0., false, false, false);
        let image = frame.view();
        let (w, h) = (image.width as u32, image.height as u32);
        let input = [supplied_region(corners)];
        let local = scanner.find_regions_gray(&frame.bytes, w, h, frame.stride,
            LocalizationOptions { symbologies: Some(formats().into()), ..LocalizationOptions::default() }).unwrap();
        assert_eq!(local.regions.len(), 1);
        corners_near(local.regions[0].corners, corners, pitch);
        let localized = decoder.decode_regions_gray(&frame.bytes, w, h, frame.stride,
            &input, DecodeOptions { symbologies: Some(formats().into()), ..DecodeOptions::default() }).unwrap();
        assert_eq!(localized.localization_ms, 0.);
        let scanned = scanner.scan_gray(&frame.bytes, w, h, frame.stride,
            ScanOptions { symbologies: Some(formats().into()), ..ScanOptions::default() }).unwrap();
        for result in [localized, scanned] {
            let matching: Vec<_> = result.barcodes.into_iter()
                .filter(|record| record.symbology == "AZTEC").collect();
            assert_eq!(matching.len(), 1, "{name}");
            let record = &matching[0];
            let info = record.aztec_info.as_ref().unwrap();
            assert_eq!((&info.payload_bytes, info.compact, info.layers), (&payload, compact, layers));
            assert_eq!(info.has_text.then_some(record.text.as_str()), text);
            assert_eq!((record.votes, record.scanlines), (1, 0));
            assert!(record.qr_info.is_none() && record.data_matrix_info.is_none() && record.pdf417_info.is_none());
            if layers == 32 { long_record = Some(record.clone()); }
        }
        if name == "compact-binary" {
            for selection in [earlier, SymbologySet::EMPTY] {
                let result = decoder.decode_regions_gray(&frame.bytes, w, h, frame.stride, &input,
                    DecodeOptions { symbologies: Some(selection.into()), ..DecodeOptions::default() }).unwrap();
                assert!(result.barcodes.iter().all(|item| item.aztec_info.is_none()));
                if selection.is_empty() { assert!(result.complete && result.barcodes.is_empty()); }
            }
        }
    }
    drop(scanner);
    drop(decoder);
    let record = long_record.unwrap();
    assert_eq!(record.aztec_info.unwrap().payload_bytes, b"\0\xffA\0".repeat(192));
}

#[test]
fn public_actors_preserve_caps_deadlines_and_commit_order() {
    use crate::{ExecutionOptions, LocalizationOptions, LocalizationStop, ScanOptions, Scanner};
    let mut frame = Frame::new(340, 180);
    let grid = Grid::named("compact-text");
    let left = frame.paint(&grid, [83., 89.], 8., 0., false, false, false);
    let right = frame.paint(&grid, [253., 90.], 8., 0., false, false, false);
    let mut previous = None;
    for max_participants in 1..=crate::ExecutionOwner::available_participants().min(2) {
        let mut scanner = Scanner::with_execution_options(ExecutionOptions { max_participants }).unwrap();
        let op = ScanOptions { symbologies: Some(formats().into()), ..ScanOptions::default() };
        let run = |scanner: &mut Scanner, options| scanner.scan_gray(
            &frame.bytes, frame.width as u32, frame.height as u32, frame.stride, options).unwrap();
        let first = run(&mut scanner, ScanOptions { budget_ms: 1, ..op });
        assert_eq!(first.stop_reason, LocalizationStop::Deadline);
        assert!(first.barcodes.is_empty());
        let local = scanner.find_regions_gray(&frame.bytes, frame.width as u32, frame.height as u32, frame.stride,
            LocalizationOptions { symbologies: Some(formats().into()), max_regions: 1, ..LocalizationOptions::default() }).unwrap();
        assert_eq!(local.stop_reason, LocalizationStop::RegionLimit);
        assert_eq!(local.regions.len(), 1);
        let capped = run(&mut scanner, ScanOptions { max_regions: 1, ..op });
        assert_eq!(capped.stop_reason, LocalizationStop::RegionLimit);
        assert_eq!(capped.barcodes.len(), 1);
        let recovered = run(&mut scanner, op);
        assert_eq!(recovered.barcodes.len(), 2);
        for (barcode, corners) in recovered.barcodes.iter().zip([left, right]) {
            assert_eq!(barcode.text, "BARRY42");
            corners_near(barcode.corners, corners, 5.);
        }
        if let Some(prior) = previous { assert_eq!(recovered.barcodes, prior); }
        previous = Some(recovered.barcodes);
    }
}
