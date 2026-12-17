// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//
//! Public native ownership, scheduling and pixel-boundary regressions.
//! All PDF pixels originate in immutable independent writer facts, never reader output.
//! These tests cross the public owner boundary: generated writer pixels enter
//! scan or supplied-region APIs and returned snapshots must survive scratch reuse.
//! Geometry, binary payload and family metadata are checked separately from
//! scheduling/deadline outcomes; localization alone does not imply valid payload.
use super::test_images::{self, Raster, VECTORS};
use crate::{
    Barcode, DecodeOptions, DecodingResult, ExecutionOptions, LocalizationOptions, LocalizationStop,
    EanUpcSubtype, Pdf417Subtype, Pdf417SubtypeSet, Pdf417Variant, Region, RegionDecoder,
    ScanError, ScanOptions, Scanner, Symbology, SymbologySelection, SymbologySet,
};

/// Decode explicit image-pixel regions with the public grayscale owner API.
fn supplied(decoder: &mut RegionDecoder, image: &Raster, regions: &[Region]) -> DecodingResult {
    let result = decoder
        .decode_regions_gray(
            &image.pixels,
            image.width,
            image.height,
            image.stride,
            regions,
            DecodeOptions::default(),
        )
        .expect("valid independent pixels");
    assert!(result.complete, "supplied stop: {:?}", result.stop_reason);
    assert_eq!(result.localization_ms, 0.);
    result
}
/// Scan generated grayscale pixels through localization and decoding together.
fn scanned(scanner: &mut Scanner, image: &Raster) -> DecodingResult {
    scanner
        .scan_gray(
            &image.pixels,
            image.width,
            image.height,
            image.stride,
            ScanOptions::default(),
        )
        .expect("valid independent pixels")
}
/// Compare counted payload, variant/layout metadata and supplied geometry to a vector.
fn assert_pdf(barcode: &Barcode, index: usize, region: &Region) {
    let f = &VECTORS[index];
    assert_eq!(barcode.symbology, "PDF417");
    let info = barcode
        .pdf417_info
        .as_ref()
        .expect("owned counted PDF payload");
    assert_eq!(info.payload_bytes, f.payload);
    assert_eq!(
        (info.variant, info.rows, info.columns),
        (f.variant, f.rows, f.columns)
    );
    assert_eq!(info.subtype(), match f.variant {
        Pdf417Variant::Full | Pdf417Variant::Compact => Pdf417Subtype::Standard,
        Pdf417Variant::Micro => Pdf417Subtype::MicroPdf417,
    });
    assert_eq!(
        (info.error_correction_level, info.error_correction_codewords),
        (f.ecc, f.check_words)
    );
    assert_eq!(info.corrected_codewords, 0);
    assert_eq!(info.eci, f.eci);
    let controls = f.eci.map(|eci| vec![(0, 927, eci)]).unwrap_or_default();
    assert_eq!(info.eci_controls, controls);
    assert!(!info.reader_initialization);
    assert!(info.macro_info.is_none());
    if let Ok(text) = std::str::from_utf8(f.payload) {
        assert!(info.has_text);
        assert_eq!(barcode.text, text);
    } else {
        assert!(!info.has_text);
        assert!(barcode.text.is_empty());
    }
    assert!(barcode.qr_info.is_none() && barcode.data_matrix_info.is_none());
    assert_eq!((barcode.votes, barcode.scanlines), (1, 0));
    assert!(barcode.fit_error.is_finite() && barcode.fit_error >= 0.);
    assert!(
        test_images::body_iou(&barcode.corners, region) >= 0.80,
        "body geometry: {:?}, expected {:?}",
        barcode.corners,
        region.corners
    );
}

/// Exercise all three variants through both public pixel entrypoints.
#[test]
fn native_public_full_compact_micro_counted_bytes_and_metadata_from_writer_pixels() {
    let mut scanner = Scanner::new();
    let mut decoder = RegionDecoder::new();
    for index in 0..VECTORS.len() {
        let (image, region) = test_images::pdf(index);
        assert_eq!(
            image.pixels.len(),
            image.stride * (image.height as usize - 1) + image.width as usize
        );
        let decoded = supplied(&mut decoder, &image, &[region.clone()]);
        assert_eq!(decoded.barcodes.len(), 1, "supplied fixture {index}");
        assert_pdf(&decoded.barcodes[0], index, &region);
        let result = scanned(&mut scanner, &image);
        assert_eq!(
            result.barcodes.len(),
            1,
            "scan fixture {index}: {:?}",
            result.barcodes
        );
        assert_pdf(&result.barcodes[0], index, &region);
        let localized = scanner
            .find_regions_gray(
                &image.pixels,
                image.width,
                image.height,
                image.stride,
                LocalizationOptions::default(),
            )
            .unwrap();
        assert!(
            localized
                .regions
                .iter()
                .any(|r| test_images::body_iou(&r.corners, &region) >= 0.80),
            "localization fixture {index}: {:?}",
            localized.regions
        );
    }
}

/// Returned snapshots must outlive later owner calls and owner destruction.
#[test]
fn retained_results_survive_long_short_failed_successful_reuse_and_owner_drop() {
    let mut decoder = RegionDecoder::new();
    let mut scanner = Scanner::new();
    let (mut long_image, long_region) = test_images::pdf(4);
    let retained = supplied(&mut decoder, &long_image, &[long_region.clone()]);
    let retained_scan = scanned(&mut scanner, &long_image);
    assert_eq!(retained.barcodes.len(), 1);
    assert_eq!(retained_scan.barcodes.len(), 1);
    let snapshot = retained.clone();
    let scan_snapshot = retained_scan.clone();
    long_image.pixels.fill(255);
    for index in [2, 0] {
        let (image, region) = test_images::pdf(index);
        let result = supplied(&mut decoder, &image, &[region.clone()]);
        assert_eq!(result.barcodes.len(), 1);
        assert_pdf(&result.barcodes[0], index, &region);
        let result = scanned(&mut scanner, &image);
        assert_eq!(result.barcodes.len(), 1);
        assert_pdf(&result.barcodes[0], index, &region);
        assert!(supplied(&mut decoder, &long_image, &[long_region.clone()])
            .barcodes
            .is_empty());
        assert!(scanned(&mut scanner, &long_image).barcodes.is_empty());
    }
    let (image, region) = test_images::pdf(5);
    let final_result = supplied(&mut decoder, &image, &[region.clone()]);
    assert_eq!(final_result.barcodes.len(), 1);
    assert_pdf(&final_result.barcodes[0], 5, &region);
    let final_scan = scanned(&mut scanner, &image);
    assert_eq!(final_scan.barcodes.len(), 1);
    assert_pdf(&final_scan.barcodes[0], 5, &region);
    drop(decoder);
    drop(scanner);
    assert_eq!(retained, snapshot);
    assert_eq!(retained_scan, scan_snapshot);
    assert_pdf(&retained.barcodes[0], 4, &long_region);
    assert_pdf(&retained_scan.barcodes[0], 4, &long_region);
}

/// Verify the same actual thread reaches structural and payload kernels across
/// both public handles. The enabled geometry helpers are forbidden to enter them.
#[cfg(not(target_arch = "wasm32"))]
#[test]
fn public_mixed_and_supplied_kernels_share_one_recognition_thread() {
    use crate::execution::trace;
    let mut image = Raster::new(640, 480);
    let pdf = image.pdf(0, 96, 70);
    let ean = image.ean8(220, 250);
    let mut scanner = Scanner::new();
    let mut decoder = RegionDecoder::new();
    let scan = scanned(&mut scanner, &image);
    assert_eq!(scan.barcodes.len(), 2);
    assert_pdf(&scan.barcodes[0], 0, &pdf);
    assert_eq!(scan.barcodes[1].text, "96385074");
    assert!(test_images::body_iou(&scan.barcodes[1].corners, &ean) >= 0.8);
    let (owner, events) = scanner.execution.recognition_trace();
    assert_ne!(owner, std::thread::current().id());
    let expected = trace::LINEAR | trace::STRUCTURE | trace::ACTOR;
    assert_eq!(events & expected, expected);

    let mut grid = Raster::new(320, 240);
    let qr = grid.qr(100, 60);
    let result = supplied(&mut decoder, &grid, &[qr]);
    assert_eq!(result.barcodes[0].text, "000123456789");
    let (other, events) = decoder.execution.recognition_trace();
    assert_eq!(owner, other);
    assert_ne!(events & trace::MATRIX, 0);
    let found = scanner.find_regions_gray(&grid.pixels, grid.width, grid.height, grid.stride,
        LocalizationOptions::default()).unwrap();
    assert!(!found.regions.is_empty());
    assert_eq!(scanner.execution.recognition_trace(), (owner, trace::STRUCTURE));
}

/// Family changes must clear metadata belonging to the previous symbol family.
#[test]
fn pdf_qr_datamatrix_and_linear_reuse_clears_each_other_metadata() {
    let mut decoder = RegionDecoder::new();
    let mut scanner = Scanner::new();
    for family in 0..3 {
        let pdf_index = if family == 0 { 5 } else { 0 };
        let (pdf_image, pdf_region) = test_images::pdf(pdf_index);
        let before = supplied(&mut decoder, &pdf_image, &[pdf_region.clone()]);
        let before_scan = scanned(&mut scanner, &pdf_image);
        assert_eq!(before.barcodes.len(), 1);
        assert_eq!(before_scan.barcodes.len(), 1);
        let mut image = Raster::new(640, 480);
        let (region, symbology, text) = match family {
            0 => (image.qr(220, 160), "QR_CODE", "000123456789"),
            1 => (image.datamatrix(220, 160), "DATA_MATRIX", "DM"),
            _ => (image.ean8(220, 180), "EAN_UPC", "96385074"),
        };
        for result in [
            supplied(&mut decoder, &image, &[region]),
            scanned(&mut scanner, &image),
        ] {
            assert_eq!(result.barcodes.len(), 1, "{symbology}");
            let b = &result.barcodes[0];
            assert_eq!((&*b.symbology, &*b.text), (symbology, text));
            assert!(b.pdf417_info.is_none());
            assert_eq!(b.qr_info.is_some(), family == 0);
            assert_eq!(b.data_matrix_info.is_some(), family == 1);
            assert_eq!(b.ean_upc_info.map(|info| info.subtype), (family == 2).then_some(EanUpcSubtype::Ean8));
        }
        let after = supplied(&mut decoder, &pdf_image, &[pdf_region.clone()]);
        let after_scan = scanned(&mut scanner, &pdf_image);
        assert_eq!(after.barcodes.len(), 1);
        assert_eq!(after_scan.barcodes.len(), 1);
        for result in [&before, &before_scan, &after, &after_scan] {
            assert_pdf(&result.barcodes[0], pdf_index, &pdf_region);
        }
    }
}

/// Tiny budgets must still validate inputs, clear stale output and permit reuse.
#[test]
fn one_ms_validates_and_deadlines_without_stale_output_then_unlimited_recovers() {
    let (image, region) = test_images::pdf(0);
    let mut scanner = Scanner::new();
    let mut decoder = RegionDecoder::new();
    assert_eq!(
        supplied(&mut decoder, &image, &[region.clone()])
            .barcodes
            .len(),
        1
    );
    assert_eq!(scanned(&mut scanner, &image).barcodes.len(), 1);
    let scan = scanner
        .scan_gray(
            &image.pixels,
            image.width,
            image.height,
            image.stride,
            ScanOptions {
                budget_ms: 1,
                max_regions: 32,
                symbologies: None,
            },
        )
        .unwrap();
    let decode = decoder
        .decode_regions_gray(
            &image.pixels,
            image.width,
            image.height,
            image.stride,
            &[region.clone()],
            DecodeOptions { budget_ms: 1, symbologies: None },
        )
        .unwrap();
    for result in [scan, decode] {
        assert!(result.barcodes.is_empty() && !result.complete);
        assert_eq!(result.stop_reason, LocalizationStop::Deadline);
        assert_eq!(result.localization_ms, 0.);
    }
    let localize = scanner
        .find_regions_gray(
            &image.pixels,
            image.width,
            image.height,
            image.stride,
            LocalizationOptions {
                budget_ms: 1,
                max_regions: 32,
                symbologies: None,
            },
        )
        .unwrap();
    assert!(localize.regions.is_empty() && !localize.complete);
    assert_eq!(localize.stop_reason, LocalizationStop::Deadline);
    for (width, height, stride, length, expected) in [
        (
            0,
            image.height,
            image.stride,
            image.pixels.len(),
            ScanError::InvalidDimensions,
        ),
        (
            65536,
            1,
            65536,
            image.pixels.len(),
            ScanError::InvalidDimensions,
        ),
        (
            image.width,
            0,
            image.stride,
            image.pixels.len(),
            ScanError::InvalidDimensions,
        ),
        (
            image.width,
            image.height,
            image.width as usize - 1,
            image.pixels.len(),
            ScanError::InvalidStride,
        ),
        (
            image.width,
            image.height,
            image.stride,
            image.pixels.len() - 1,
            ScanError::BufferTooSmall,
        ),
    ] {
        let pixels = &image.pixels[..length];
        assert_eq!(
            scanner.scan_gray(
                pixels,
                width,
                height,
                stride,
                ScanOptions {
                    budget_ms: 1,
                    max_regions: 32,
                    symbologies: None,
                }
            ),
            Err(expected)
        );
        assert_eq!(
            scanner.find_regions_gray(
                pixels,
                width,
                height,
                stride,
                LocalizationOptions {
                    budget_ms: 1,
                    max_regions: 32,
                    symbologies: None,
                }
            ),
            Err(expected)
        );
        assert_eq!(
            decoder.decode_regions_gray(pixels, width, height, stride, &[region.clone()],
                DecodeOptions { budget_ms: 1, symbologies: None }),
            Err(expected)
        );
    }
    let mut invalid = region.clone();
    invalid.corners[0] = f64::NAN;
    assert_eq!(
        decoder.decode_regions_gray(
            &image.pixels,
            image.width,
            image.height,
            image.stride,
            &[invalid],
            DecodeOptions { budget_ms: 1, symbologies: None }
        ),
        Err(ScanError::InvalidDecodingRegion)
    );
    let recovered = supplied(&mut decoder, &image, &[region.clone()]);
    assert_eq!(recovered.barcodes.len(), 1);
    assert_pdf(&recovered.barcodes[0], 0, &region);
    let recovered = scanned(&mut scanner, &image);
    assert_eq!(recovered.barcodes.len(), 1);
    assert_pdf(&recovered.barcodes[0], 0, &region);
}

/// Successful legacy work must not starve PDF or merge distinct equal payloads.
#[test]
fn full_scan_services_pdf_even_when_legacy_succeeds_and_keeps_separate_identical_bodies() {
    let mut scanner = Scanner::new();
    let mut mixed = Raster::new(640, 480);
    let pdf = mixed.pdf(0, 96, 70);
    let ean = mixed.ean8(220, 250);
    let result = scanned(&mut scanner, &mixed);
    assert_eq!(
        result.barcodes.len(),
        2,
        "mixed image: {:?}",
        result.barcodes
    );
    let stacked = result
        .barcodes
        .iter()
        .find(|b| b.symbology == "PDF417")
        .unwrap();
    assert_pdf(stacked, 0, &pdf);
    let legacy = result
        .barcodes
        .iter()
        .find(|b| b.symbology == "EAN_UPC")
        .unwrap();
    assert_eq!(legacy.text, "96385074");
    assert_eq!(legacy.ean_upc_info.unwrap().subtype, EanUpcSubtype::Ean8);
    assert!(legacy.pdf417_info.is_none());
    assert!(test_images::body_iou(&legacy.corners, &ean) >= 0.8);

    let mut repeated = Raster::new(960, 480);
    let left = repeated.pdf(0, 64, 160);
    let right = repeated.pdf(0, 560, 160);
    let result = scanned(&mut scanner, &repeated);
    assert_eq!(result.barcodes.len(), 2, "separate same-payload bodies");
    for expected in [&left, &right] {
        let matching: Vec<_> = result
            .barcodes
            .iter()
            .filter(|b| test_images::body_iou(&b.corners, expected) >= 0.8)
            .collect();
        assert_eq!(matching.len(), 1);
        assert_pdf(matching[0], 0, expected);
    }
}

/// Region deduplication and output reordering must retain each symbol's metadata.
#[test]
fn supplied_duplicate_compaction_and_reordering_preserve_distinct_pdf_metadata() {
    let mut image = Raster::new(960, 480);
    let full = image.pdf(4, 64, 80);
    let micro = image.pdf(5, 600, 260);
    let mut decoder = RegionDecoder::new();
    // Reversed input order plus an overlapping repeated source exercises commit,
    // copy and duplicate compaction with unequal bytes, ECI and layout metadata.
    let supplied_result = supplied(
        &mut decoder,
        &image,
        &[micro.clone(), full.clone(), micro.clone()],
    );
    let mut scanner = Scanner::new();
    let scan_result = scanned(&mut scanner, &image);
    for result in [&supplied_result, &scan_result] {
        assert_eq!(result.barcodes.len(), 2);
        for (index, region) in [(4, &full), (5, &micro)] {
            let matching: Vec<_> = result
                .barcodes
                .iter()
                .filter(|b| test_images::body_iou(&b.corners, region) >= 0.8)
                .collect();
            assert_eq!(matching.len(), 1);
            assert_pdf(matching[0], index, region);
        }
    }
}

/// Framing can support geometry even when codeword correction cannot yield bytes.
#[test]
fn public_geometry_only_localizes_uncorrectable_data_without_publishing_payload() {
    let (mut image, region) = test_images::pdf(0);
    // Retain every start/stop and row indicator; erase all data codewords.
    image.fill(
        region.left as usize + 34 * 3,
        region.top as usize,
        region.left as usize + (34 + 17 * VECTORS[0].columns as usize) * 3,
        region.bottom as usize,
        255,
    );
    let mut scanner = Scanner::new();
    let localized = scanner
        .find_regions_gray(
            &image.pixels,
            image.width,
            image.height,
            image.stride,
            LocalizationOptions::default(),
        )
        .unwrap();
    assert!(localized
        .regions
        .iter()
        .any(|r| test_images::body_iou(&r.corners, &region) >= 0.8));
    let mut decoder = RegionDecoder::new();
    assert!(supplied(&mut decoder, &image, &[region])
        .barcodes
        .is_empty());
    assert!(scanned(&mut scanner, &image).barcodes.is_empty());
}

/// A small vertical separation must not merge distinct thin Micro symbols.
#[test]
fn thin_micro_identical_payloads_with_ten_pixel_vertical_gap_remain_two_bodies() {
    let mut image = Raster::new(640, 480);
    let upper = image.pdf(6, 120, 180);
    let lower = image.pdf(6, 120, upper.bottom as usize + 10);
    assert_eq!(upper.bottom - upper.top, 24);
    assert!(upper.right - upper.left > 250);
    assert_eq!(lower.top - upper.bottom, 10);
    let mut scanner = Scanner::new();
    let localized = scanner
        .find_regions_gray(
            &image.pixels,
            image.width,
            image.height,
            image.stride,
            LocalizationOptions::default(),
        )
        .unwrap();
    let result = scanned(&mut scanner, &image);
    assert_eq!(
        result.barcodes.len(),
        2,
        "thin identical Micro bodies must not be merged"
    );
    let mut decoder = RegionDecoder::new();
    let supplied_result = supplied(&mut decoder, &image, &[lower.clone(), upper.clone()]);
    assert_eq!(supplied_result.barcodes.len(), 2);
    for expected in [&upper, &lower] {
        assert_eq!(
            localized
                .regions
                .iter()
                .filter(|r| test_images::body_iou(&r.corners, expected) >= 0.8)
                .count(),
            1
        );
        for decoded in [&result, &supplied_result] {
            let matched: Vec<_> = decoded
                .barcodes
                .iter()
                .filter(|b| test_images::body_iou(&b.corners, expected) >= 0.8)
                .collect();
            assert_eq!(matched.len(), 1);
            assert_pdf(matched[0], 6, expected);
        }
    }
}

/// Source evidence refines geometry rather than duplicating coincident proposals.
#[test]
fn source_fitted_pdf_geometry_refines_coincident_linear_proposals() {
    let fixture = &VECTORS[0];
    let width = (fixture.matrix[0].len() * 3 + 128) as u32;
    let height = (fixture.matrix.len() * fixture.row_height * 3 + 128) as u32;
    let mut image = Raster::new(width, height);
    let expected = image.pdf(0, 64, 64);
    let mut scanner = Scanner::new();
    let localized = scanner
        .find_regions_gray(
            &image.pixels,
            image.width,
            image.height,
            image.stride,
            LocalizationOptions::default(),
        )
        .unwrap();
    assert!(localized.complete);
    assert!(
        localized
            .regions
            .iter()
            .any(|region| test_images::body_iou(&region.corners, &expected) >= 0.80),
        "source-supported edges were suppressed by approximate generic geometry"
    );
}

/// Per-call family admission precedes conflicts and remains correct across reuse.
#[test]
fn requested_sets_gate_mixed_pixels_before_conflicts_and_survive_reuse() {
    let mut image = Raster::new(640, 480);
    let pdf = image.pdf(0, 96, 70);
    let ean = image.ean8(220, 250);
    let mut scanner = Scanner::with_execution_options(ExecutionOptions { max_participants: 1 }).unwrap();
    let mut decoder = RegionDecoder::with_execution_options(ExecutionOptions { max_participants: 1 }).unwrap();
    assert_eq!(scanner.supported_symbologies(), SymbologySet::ALL);
    assert_eq!(decoder.supported_symbologies(), SymbologySet::ALL);
    for (requested, expected) in [
        (SymbologySet::EMPTY.with(Symbology::Pdf417).into(), "PDF417"),
        (SymbologySelection::from_words(0x20000, 2, 0, 7, 0, -1, 7, 3, 127, 1).unwrap(), "EAN_UPC"),
    ] {
        let result = scanner.scan_gray(&image.pixels, image.width, image.height, image.stride,
            ScanOptions { budget_ms: 5000, symbologies: Some(requested), ..ScanOptions::default() }).unwrap();
        assert!(result.complete, "{result:?}");
        assert_eq!(result.barcodes.len(), 1, "{result:?}");
        assert_eq!(result.barcodes[0].symbology, expected);
        assert_eq!(result.execution.participant_limit, 1);
        let supplied = decoder.decode_regions_gray(&image.pixels, image.width, image.height, image.stride,
            &[pdf.clone(), ean.clone()], DecodeOptions { budget_ms: 5000, symbologies: Some(requested) }).unwrap();
        assert_eq!(supplied.barcodes.len(), 1, "{supplied:?}");
        assert_eq!(supplied.barcodes[0].symbology, expected);
        assert_eq!(supplied.localization_ms, 0.);
        let localized = scanner.find_regions_gray(&image.pixels, image.width, image.height, image.stride,
            LocalizationOptions { symbologies: Some(requested), ..LocalizationOptions::default() }).unwrap();
        assert!(localized.complete, "{localized:?}");
        let wanted = if expected == "PDF417" { &pdf } else { &ean };
        let disabled = if expected == "PDF417" { &ean } else { &pdf };
        assert!(localized.regions.iter().any(|r| test_images::body_iou(&r.corners, wanted) >= 0.8));
        assert!(!localized.regions.iter().any(|r| test_images::body_iou(&r.corners, disabled) >= 0.8));
    }
    let retained = scanned(&mut scanner, &image);
    assert_eq!(retained.barcodes.len(), 2);
    let snapshot = retained.barcodes.clone();
    let empty_scan = scanner.scan_gray(&image.pixels, image.width, image.height, image.stride,
        ScanOptions { budget_ms: u64::MAX, symbologies: Some(SymbologySet::EMPTY.into()), ..ScanOptions::default() }).unwrap();
    let empty_locate = scanner.find_regions_gray(&image.pixels, image.width, image.height, image.stride,
        LocalizationOptions { symbologies: Some(SymbologySet::EMPTY.into()), ..LocalizationOptions::default() }).unwrap();
    let empty_decode = decoder.decode_regions_gray(&image.pixels, image.width, image.height, image.stride,
        &[pdf.clone(), ean], DecodeOptions { budget_ms: u64::MAX, symbologies: Some(SymbologySet::EMPTY.into()) }).unwrap();
    assert!(empty_scan.complete && empty_scan.barcodes.is_empty());
    assert!(empty_locate.complete && empty_locate.regions.is_empty());
    assert!(empty_decode.complete && empty_decode.barcodes.is_empty());
    for execution in [empty_scan.execution, empty_locate.execution, empty_decode.execution] {
        assert_eq!(execution.participants_used, 0);
        assert_eq!(execution.peak_participants, 0);
    }
    assert_eq!(scanner.workspace.decoder.count, 0);
    assert_eq!(scanner.workspace.localizer.count, 0);
    assert_eq!(decoder.decoder.count, 0);
    assert_eq!(retained.barcodes, snapshot);
    assert_eq!(scanned(&mut scanner, &image).barcodes.len(), 2);
    assert_eq!(supplied(&mut decoder, &image, &[pdf]).barcodes.len(), 1);
}

/// A disabled PDF sibling cannot publish geometry or suppress a separate selected variant.
#[test]
fn pdf417_physical_subtypes_gate_mixed_source_and_supplied_geometry() {
    assert!(SymbologySet::from_bits(1 << 12).is_none(), "former standalone Micro family bit");
    let mut image = Raster::new(640, 480);
    let full = image.pdf(0, 80, 70);
    let compact = image.pdf(1, 400, 110);
    let micro_body = image.pdf(5, 100, 260);
    let bodies = [&micro_body, &compact, &full];
    let regions = [micro_body.clone(), compact.clone(), full.clone()];
    let fixtures = [5, 1, 0];
    let pdf = SymbologySet::EMPTY.with(Symbology::Pdf417);
    let standard = Pdf417SubtypeSet::EMPTY.with(Pdf417Subtype::Standard);
    let micro = Pdf417SubtypeSet::EMPTY.with(Pdf417Subtype::MicroPdf417);
    let mut scanner = Scanner::new();
    let mut decoder = RegionDecoder::new();
    for (enabled, pdf417_subtypes, expected) in [
        (pdf, standard, [false, true, true]),
        (pdf, micro, [true, false, false]),
        (pdf, Pdf417SubtypeSet::EMPTY, [false; 3]),
        (SymbologySet::EMPTY, Pdf417SubtypeSet::ALL, [false; 3]),
        (pdf, Pdf417SubtypeSet::ALL, [true; 3]),
    ] {
        let selection = Some(SymbologySelection { pdf417_subtypes, ..enabled.into() });
        let (pixels, w, h, stride) = (&image.pixels, image.width, image.height, image.stride);
        let scan = scanner.scan_gray(pixels, w, h, stride,
            ScanOptions { symbologies: selection, ..ScanOptions::default() }).unwrap();
        let supplied = decoder.decode_regions_gray(pixels, w, h, stride, &regions,
            DecodeOptions { symbologies: selection, ..DecodeOptions::default() }).unwrap();
        let localized = scanner.find_regions_gray(pixels, w, h, stride,
            LocalizationOptions { symbologies: selection, ..LocalizationOptions::default() }).unwrap();
        assert!(localized.complete, "{selection:?}: {localized:?}");
        for result in [&scan, &supplied] {
            assert!(result.complete, "{selection:?}: {result:?}");
            assert_eq!(result.barcodes.len(), expected.into_iter().filter(|&b| b).count(),
                "{selection:?}: {result:?}");
        }
        for ((body, index), selected) in bodies.into_iter().zip(fixtures).zip(expected) {
            let localized = localized.regions.iter()
                .filter(|r| test_images::body_iou(&r.corners, body) >= 0.80).count();
            assert_eq!(localized, selected as usize, "{selection:?}, writer fixture {index}");
            for result in [&scan, &supplied] {
                let mut matching = result.barcodes.iter()
                    .filter(|b| test_images::body_iou(&b.corners, body) >= 0.80);
                let barcode = matching.next();
                assert_eq!(barcode.is_some(), selected, "{selection:?}, writer fixture {index}");
                if let Some(barcode) = barcode {
                    assert_pdf(barcode, index, body);
                }
                assert!(matching.next().is_none());
            }
        }
    }
}
