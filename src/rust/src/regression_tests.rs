// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Recognition regressions for record replacement, polygon overlap and numerics.
//! Fixtures isolate spatial uniqueness from payload identity and verify that reuse
//! never aliases an already captured binary result. Floating-point cases pin tie,
//! NaN and separate binary32 rounding behavior rather than approximate accuracy.

//! Consumer invariants ported from independent Python geometry/overlap fixtures.
//! No reader tables, image corpus, generated source, or external runtime oracle.
use crate::{
    EanUpcInfo, EanUpcSubtype,
    geometry::Geometry,
    numeric::{f32_add, f32_mul, maximum, minimum},
    pipeline::decoding::RegionDecoderKernel,
    pipeline::pool::RecordPool,
};

/// Regression contract: signed scratch indices preserve negative and target width boundaries.
#[test]
fn signed_scratch_indices_preserve_negative_and_target_width_boundaries() {
    for value in [0, 1, 255, i32::MAX as i64, i32::MAX as i64 + 1, i64::MAX] {
        match usize::try_from(value) {
            Ok(expected) => assert_eq!(crate::numeric::checked_scratch_index(value), expected),
            Err(_) => assert!(std::panic::catch_unwind(|| crate::numeric::checked_scratch_index(value)).is_err()),
        }
    }
    for value in [-1, i64::MIN] {
        assert!(std::panic::catch_unwind(|| crate::numeric::checked_scratch_index(value)).is_err());
    }
}

/// Construct four ordered x/y corners from explicit axis-aligned pixel bounds.
fn rectangle(left: f64, top: f64, right: f64, bottom: f64) -> [f64; 8] {
    [left, top, right, top, right, bottom, left, bottom]
}

#[derive(Debug, PartialEq)]
struct Snapshot {
    text: String,
    symbology: String,
    bounds: [i64; 4],
    corners: Vec<f64>,
    ean_upc_info: Option<EanUpcInfo>,
    fit_error: f64,
    votes: i64,
    scanlines: i64,
    payload: Vec<i64>,
    matrix_size: [i64; 2],
    qr_info: [i64; 3],
    qr_warp: Vec<f64>,
}

/// Own a full record copy before scratch reuse so replacement/aliasing assertions are independent.
fn snapshot(records: &RecordPool, decoder: &RegionDecoderKernel, index: i64) -> Snapshot {
    let record = decoder.slots.get(records, index).borrow();
    Snapshot {
        text: record.text.clone(),
        symbology: record.symbology.clone(),
        bounds: [record.left, record.top, record.right, record.bottom],
        corners: record.corners.to_vec(),
        ean_upc_info: record.ean_upc_info,
        fit_error: record.fit_error,
        votes: record.votes,
        scanlines: record.scanlines,
        payload: record.dm_payload[..record.dm_payload_length as usize].to_vec(),
        matrix_size: [record.dm_rows, record.dm_columns],
        qr_info: [record.qr_version, record.qr_level, record.qr_mask],
        qr_warp: record.qr_warp.to_vec(),
    }
}

/// Populate a candidate record and submit it through the normal spatial-conflict replacement path.
fn offer(
    records: &RecordPool,
    decoder: &mut RegionDecoderKernel,
    corners: [f64; 8],
    error: f64,
    kind: &str,
    text: &str,
    evidence: i64,
    payload: &[i64],
) -> bool {
    {
        let mut record = decoder.record.get(records).borrow_mut();
        record.text = text.into();
        let subtype = EanUpcSubtype::from_name(kind);
        record.symbology = if subtype.is_some() { "EAN_UPC" } else { kind }.into();
        record.ean_upc_info = subtype.map(|subtype| EanUpcInfo { subtype, supplement_length: 0 });
        record.corners.copy_from_slice(&corners);
        record.left = corners
            .iter()
            .step_by(2)
            .copied()
            .fold(f64::INFINITY, f64::min)
            .floor() as i64;
        record.top = corners
            .iter()
            .skip(1)
            .step_by(2)
            .copied()
            .fold(f64::INFINITY, f64::min)
            .floor() as i64;
        record.right = corners
            .iter()
            .step_by(2)
            .copied()
            .fold(f64::NEG_INFINITY, f64::max)
            .ceil() as i64;
        record.bottom = corners
            .iter()
            .skip(1)
            .step_by(2)
            .copied()
            .fold(f64::NEG_INFINITY, f64::max)
            .ceil() as i64;
        record.fit_error = error;
        record.votes = if matches!(kind, "QR_CODE" | "DATA_MATRIX") {
            1
        } else {
            evidence
        };
        record.scanlines = if matches!(kind, "QR_CODE" | "DATA_MATRIX") {
            0
        } else {
            evidence + 1
        };
        record.clear_datamatrix();
        if kind == "DATA_MATRIX" {
            record.dm_payload_length = payload.len() as i64;
            record.dm_payload[..payload.len()].copy_from_slice(payload);
            record.dm_rows = if payload.len() > 5 { 144 } else { 8 };
            record.dm_columns = if payload.len() > 5 { 144 } else { 18 };
        }
        record.qr_version = if kind == "QR_CODE" { 3 } else { 0 };
        record.qr_level = if kind == "QR_CODE" { 2 } else { -1 };
        record.qr_mask = if kind == "QR_CODE" { 5 } else { -1 };
        if kind == "QR_CODE" {
            for index in 0..98 {
                record.qr_warp[index] = index as f64 / 64.0;
            }
        }
    }
    decoder._commit_record(records)
}

/// Regression contract: decoded overlap uses smaller polygon area and inclusive half boundary.
#[test]
fn decoded_overlap_uses_smaller_polygon_area_and_inclusive_half_boundary() {
    // Independent fixtures.py: containment, orientation, exact/below-half overlap.
    let body = rectangle(40.0, 60.0, 240.0, 100.0);
    for (other, expected) in [
        (rectangle(40.0, 40.0, 240.0, 120.0), 1),
        (rectangle(140.0, 60.0, 340.0, 100.0), 1),
        (rectangle(140.0001, 60.0, 340.0001, 100.0), 2),
        (rectangle(120.0, 40.0, 160.0, 120.0), 1),
        (rectangle(340.0, 60.0, 540.0, 100.0), 2),
    ] {
        let mut records = RecordPool::new();
        let mut decoder = RegionDecoderKernel::new(&mut records);
        assert!(offer(
            &records,
            &mut decoder,
            body,
            0.02,
            "EAN_13",
            "4006381333931",
            3,
            &[]
        ));
        assert!(offer(
            &records,
            &mut decoder,
            other,
            0.01,
            "EAN_8",
            "96385074",
            7,
            &[]
        ));
        assert_eq!(decoder.count, expected);
        let winner = snapshot(&records, &decoder, expected - 1);
        assert_eq!(winner.text, "96385074");
        assert_eq!(winner.symbology, "EAN_UPC");
        assert_eq!(winner.ean_upc_info, Some(EanUpcInfo {
            subtype: EanUpcSubtype::Ean8, supplement_length: 0,
        }));
        assert_eq!(winner.corners, other.to_vec());
        assert_eq!(
            (winner.votes, winner.scanlines, winner.fit_error),
            (7, 8, 0.01)
        );
    }
}

/// Regression contract: intersecting axis bounds do not merge disjoint fitted polygons.
#[test]
fn intersecting_axis_bounds_do_not_merge_disjoint_fitted_polygons() {
    let mut records = RecordPool::new();
    let mut decoder = RegionDecoderKernel::new(&mut records);
    let first = [40.0, 40.0, 240.0, 240.0, 232.0, 248.0, 32.0, 48.0];
    let second = [60.0, 40.0, 260.0, 240.0, 252.0, 248.0, 52.0, 48.0];
    assert!(offer(
        &records,
        &mut decoder,
        first,
        0.02,
        "EAN_13",
        "4006381333931",
        3,
        &[]
    ));
    assert!(offer(
        &records,
        &mut decoder,
        second,
        0.01,
        "EAN_13",
        "4006381333931",
        5,
        &[]
    ));
    assert_eq!(decoder.count, 2);
    assert_eq!(snapshot(&records, &decoder, 0).corners, first.to_vec());
    assert_eq!(snapshot(&records, &decoder, 1).corners, second.to_vec());
}

/// Regression contract: bridge candidate replaces all conflicts only after every error is better.
#[test]
fn bridge_candidate_replaces_all_conflicts_only_after_every_error_is_better() {
    for (new_error, accepted, expected_count) in
        [(0.01, true, 1), (0.025, false, 2), (0.02, false, 2)]
    {
        let mut records = RecordPool::new();
        let mut decoder = RegionDecoderKernel::new(&mut records);
        let left = rectangle(40.0, 60.0, 140.0, 100.0);
        let right = rectangle(140.0, 60.0, 240.0, 100.0);
        let bridge = rectangle(90.0, 60.0, 190.0, 100.0);
        assert!(offer(
            &records,
            &mut decoder,
            left,
            0.03,
            "CODE_128",
            "left",
            3,
            &[]
        ));
        assert!(offer(
            &records,
            &mut decoder,
            right,
            0.02,
            "CODE_128",
            "right",
            4,
            &[]
        ));
        let left_before = snapshot(&records, &decoder, 0);
        let right_before = snapshot(&records, &decoder, 1);
        assert_eq!(
            offer(
                &records,
                &mut decoder,
                bridge,
                new_error,
                "QR_CODE",
                "winner\0",
                1,
                &[]
            ),
            accepted
        );
        assert_eq!(decoder.count, expected_count);
        if accepted {
            let winner = snapshot(&records, &decoder, 0);
            assert_eq!(winner.text, "winner\0");
            assert_eq!(winner.corners, bridge.to_vec());
            assert_eq!(winner.qr_info, [3, 2, 5]);
            assert_eq!(
                winner.qr_warp,
                (0..98).map(|i| i as f64 / 64.0).collect::<Vec<_>>()
            );
            assert_eq!(
                (winner.votes, winner.scanlines, winner.fit_error),
                (1, 0, new_error)
            );
        } else {
            assert_eq!(snapshot(&records, &decoder, 0), left_before);
            assert_eq!(snapshot(&records, &decoder, 1), right_before);
        }
    }
}

/// Regression contract: equal error retains original complete record without combining evidence.
#[test]
fn equal_error_retains_original_complete_record_without_combining_evidence() {
    let mut records = RecordPool::new();
    let mut decoder = RegionDecoderKernel::new(&mut records);
    let body = rectangle(40.0, 60.0, 240.0, 100.0);
    assert!(offer(
        &records,
        &mut decoder,
        body,
        0.02,
        "QR_CODE",
        "original\0",
        3,
        &[]
    ));
    let before = snapshot(&records, &decoder, 0);
    assert!(!offer(
        &records,
        &mut decoder,
        body,
        0.02,
        "CODE_128",
        "different",
        7,
        &[]
    ));
    assert_eq!(decoder.count, 1);
    assert_eq!(snapshot(&records, &decoder, 0), before);
}

/// Regression contract: every standard obeys payload independent spatial uniqueness.
#[test]
fn every_standard_obeys_payload_independent_spatial_uniqueness() {
    // ADR0017: neither matrix type nor differing exact bytes exempts a conflict.
    for (old_kind, new_kind, old_payload, new_payload) in [
        ("DATA_MATRIX", "DATA_MATRIX", &[0, 255][..], &[1, 128][..]),
        ("DATA_MATRIX", "QR_CODE", &[0, 255][..], &[][..]),
        ("EAN_13", "DATA_MATRIX", &[][..], &[0, 255][..]),
    ] {
        let mut records = RecordPool::new();
        let mut decoder = RegionDecoderKernel::new(&mut records);
        let old_text = if old_kind == "DATA_MATRIX" {
            ""
        } else {
            "4006381333931"
        };
        let new_text = if new_kind == "DATA_MATRIX" { "" } else { "new" };
        assert!(offer(
            &records,
            &mut decoder,
            rectangle(40.0, 60.0, 240.0, 100.0),
            0.02,
            old_kind,
            old_text,
            1,
            old_payload
        ));
        assert!(offer(
            &records,
            &mut decoder,
            rectangle(40.0, 40.0, 240.0, 120.0),
            0.01,
            new_kind,
            new_text,
            1,
            new_payload
        ));
        assert_eq!(decoder.count, 1, "{old_kind} -> {new_kind}");
        let winner = snapshot(&records, &decoder, 0);
        assert_eq!(winner.symbology, new_kind);
        assert_eq!(winner.text, new_text);
        assert_eq!(winner.payload, new_payload);
    }
}

/// Regression contract: short binary winner clears old tail without aliasing retained bytes.
#[test]
fn short_binary_winner_clears_old_tail_without_aliasing_retained_bytes() {
    let mut records = RecordPool::new();
    let mut decoder = RegionDecoderKernel::new(&mut records);
    let body = rectangle(40.0, 60.0, 240.0, 100.0);
    let longer = (0..256).collect::<Vec<i64>>();
    assert!(offer(
        &records,
        &mut decoder,
        body,
        0.03,
        "DATA_MATRIX",
        "",
        1,
        &longer
    ));
    let retained = snapshot(&records, &decoder, 0);
    assert!(offer(
        &records,
        &mut decoder,
        body,
        0.01,
        "DATA_MATRIX",
        "",
        1,
        &[0, 255]
    ));
    assert_eq!(decoder.count, 1);
    let short = snapshot(&records, &decoder, 0);
    assert_eq!(short.payload, [0, 255]);
    assert_eq!(short.matrix_size, [8, 18]);
    assert_eq!(retained.payload, longer);
    let record = decoder.slots.get(&records, 0).borrow();
    assert!(record.dm_payload[2..256].iter().all(|&value| value == 0));
}

/// Regression contract: oriented geometry preserves polygon intersection containment and degeneracy.
#[test]
fn oriented_geometry_preserves_polygon_intersection_containment_and_degeneracy() {
    let mut geometry = Geometry::new();
    let crossing =
        geometry.oriented_iou(0.0, 0.0, 1.0, 0.0, 2.0, 1.0, 0.0, 0.0, 0.0, 1.0, 2.0, 1.0);
    assert!((crossing - 1.0 / 3.0).abs() < 1.0e-8);
    assert_eq!(
        geometry.oriented_iou(0.0, 0.0, 1.0, 0.0, 2.0, 1.0, 4.0, 0.0, 1.0, 0.0, 2.0, 1.0),
        0.0
    );
    let u = 0.5_f64.sqrt();
    let containment = geometry.oriented_iou(17.0, 23.0, u, u, 6.0, 4.0, 17.0, 23.0, u, u, 2.0, 1.0);
    assert!((containment - 1.0 / 12.0).abs() < 1.0e-8);
    assert_eq!(
        containment,
        geometry.oriented_iou(17.0, 23.0, u, u, 2.0, 1.0, 17.0, 23.0, u, u, 6.0, 4.0)
    );
    assert_eq!(
        geometry.oriented_iou(0.0, 0.0, 0.0, 0.0, 2.0, 1.0, 0.0, 0.0, 1.0, 0.0, 2.0, 1.0),
        0.0
    );
    assert_eq!(
        geometry.oriented_iou(0.0, 0.0, 1.0, 0.0, 0.0, 1.0, 0.0, 0.0, 1.0, 0.0, 2.0, 1.0),
        0.0
    );
}

/// Regression contract: fitted corners remain unclipped while exclusive bounds and winding reset.
#[test]
fn fitted_corners_remain_unclipped_while_exclusive_bounds_and_winding_reset() {
    let mut geometry = Geometry::new();
    geometry.set_rectangle(1.0, 1.0, 1.0, 0.0, 2.0, 1.0, 10, 10);
    assert_eq!(
        [geometry.left, geometry.top, geometry.right, geometry.bottom],
        [0, 0, 3, 2]
    );
    assert_eq!(
        &geometry.corners[..],
        &[-1.0, 0.0, 3.0, 0.0, 3.0, 2.0, -1.0, 2.0]
    );
    geometry.set_rectangle(5.0, 5.0, 0.0, 1.0, 1.0, 2.0, 10, 10);
    assert_eq!(
        [geometry.left, geometry.top, geometry.right, geometry.bottom],
        [3, 4, 7, 6]
    );
    assert_eq!(
        &geometry.corners[..],
        &[3.0, 4.0, 7.0, 4.0, 7.0, 6.0, 3.0, 6.0]
    );
}

/// Regression contract: numerical ties unordered operands and separate binary32 rounding are stable.
#[test]
fn numerical_ties_unordered_operands_and_separate_binary32_rounding_are_stable() {
    assert_eq!(minimum(0.0_f64, -0.0).to_bits(), (-0.0_f64).to_bits());
    assert_eq!(maximum(0.0_f64, -0.0).to_bits(), (-0.0_f64).to_bits());
    assert_eq!(minimum(f64::NAN, 7.0), 7.0);
    assert_eq!(maximum(f64::NAN, 7.0), 7.0);
    assert!(minimum(7.0, f64::NAN).is_nan());
    assert!(maximum(7.0, f64::NAN).is_nan());
    let a = f32::from_bits(0x3f80_0001);
    let b = f32::from_bits(0x3f7f_fffe);
    assert_eq!(f32_add(f32_mul(a, b), -1.0).to_bits(), 0);
    let single_round = (f64::from(a) * f64::from(b) - 1.0) as f32;
    assert_ne!(single_round.to_bits(), 0);
}
