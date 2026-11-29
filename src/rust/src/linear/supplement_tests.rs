// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

use super::supplement::{resolve, Probe, Terminal};
use crate::algorithm::RecordPool;
use crate::execution::ExecutionOwner;
use crate::execution::MatrixImage;
use crate::image::BarryGray;
use crate::options::{EanUpcOptions, EanUpcSubtype, EanUpcSubtypeSet, SupplementPolicy, SymbologySelection};
use crate::pipeline::decoding::RegionDecoderKernel;
use crate::pdf417::test_images::{self, Raster};
use crate::{Region, Symbology, SymbologySet};

// Independent module strings: 05 uses L/G; 00003 has check index nine and LLGLG.
const TWO: &str = concat!("1011", "0001101", "01", "0111001");
const FIVE: &str = concat!("1011", "0001101", "01", "0001101", "01", "0100111", "01",
    "0001101", "01", "0100001");
const SIXTY_ONE: &str = concat!("1011", "0101111", "01", "0110011");

fn paint(image: &mut Raster, x: usize, top: usize, bottom: usize, bits: &str) {
    for (module, bit) in bits.bytes().enumerate() {
        if bit == b'1' { image.fill(x + module * 3, top, x + (module + 1) * 3, bottom, 0); }
    }
}

fn terminal(primary: &Region, y: f64) -> Terminal {
    Terminal { end: [f64::from(primary.right), y], outward: [3., 0.] }
}

fn evidence(image: &Raster, primary: &Region, width: u32, support: &[Terminal],
    clock: impl FnMut() -> bool) -> Option<super::supplement::Attachment> {
    resolve(Probe {
        image: MatrixImage { pixels: BarryGray::new(&image.pixels), width: i64::from(width),
            height: i64::from(image.height), stride: image.stride as i64 },
        primary_corners: &primary.corners, subtype: EanUpcSubtype::Ean8, primary: "96385074",
        support, minimum_votes: 2,
    }, clock)
}

#[test]
fn ean_upc_supplement_observed_gap_quiet_and_complete_length() {
    for (bits, digits) in [(TWO, "05"), (FIVE, "00003")] {
        let (mut image, primary) = test_images::ean8();
        let start = primary.right as usize + 7 * 3;
        let end = start + bits.len() * 3;
        paint(&mut image, start, primary.top as usize + 13, primary.bottom as usize - 16, bits);
        let support = [terminal(&primary, f64::from(primary.top) + 3.),
            terminal(&primary, f64::from(primary.bottom) - 3.)];
        let result = evidence(&image, &primary, image.width, &support, || true).unwrap();
        assert_eq!(result.digits(), digits);
        let expected = test_images::rectangle(primary.left as usize, primary.top as usize,
            end, primary.bottom as usize);
        assert!(test_images::body_iou(&result.corners, &expected) >= 0.95);
        assert!(evidence(&image, &primary, end as u32 + 6, &support, || true).is_none(),
            "the last bar was visible but not the required quiet zone");
    }
}

#[test]
fn ean_upc_supplement_rejects_single_row_or_conflicting_physical_bodies() {
    let (mut image, primary) = test_images::ean8();
    let mid = (primary.top as usize + primary.bottom as usize) / 2;
    let start = primary.right as usize + 9 * 3;
    paint(&mut image, start, mid, mid + 1, TWO);
    let support = [terminal(&primary, mid as f64 + 0.5), terminal(&primary, mid as f64 + 10.)];
    assert!(evidence(&image, &primary, image.width, &support, || true).is_none());
    paint(&mut image, start, primary.top as usize + 10, mid + 1, TWO);
    paint(&mut image, start, mid + 1, primary.bottom as usize - 10, SIXTY_ONE);
    assert!(evidence(&image, &primary, image.width, &support, || true).is_none());
}

#[test]
fn ean_upc_supplement_expires_mid_probe_and_allows_next_unlimited_call() {
    let (mut image, primary) = test_images::ean8();
    let top = f64::from(primary.top);
    let start = primary.right as usize + 9 * 3;
    paint(&mut image, start, top as usize + 14, primary.bottom as usize - 14, TWO);
    let support = [terminal(&primary, top + 24.), terminal(&primary, top + 36.)];
    let mut checkpoints = 0;
    assert!(evidence(&image, &primary, image.width, &support, || {
        checkpoints += 1;
        checkpoints < 12
    }).is_none());
    assert_eq!(checkpoints, 12, "expiry was not observed inside ongoing evidence work");
    assert_eq!(evidence(&image, &primary, image.width, &support, || true).unwrap().digits(), "05");
}

#[test]
fn ean_upc_supplement_expired_fitted_primary_obeys_policy_and_keeps_owner_reusable() {
    let (mut image, primary) = test_images::ean8();
    let end = primary.right as usize + (9 + TWO.len()) * 3;
    paint(&mut image, primary.right as usize + 27, primary.top as usize + 14,
        primary.bottom as usize - 14, TWO);
    let width = i64::from(image.width);
    let height = i64::from(image.height);
    let stride = image.stride as i64;
    let pixels = BarryGray::new(&image.pixels);
    let deadline = f64::INFINITY;
    let requested = SymbologySet::EMPTY.with(Symbology::EanUpc);
    let owner = ExecutionOwner::new(1);
    let mut records = RecordPool::new();
    let mut decoder = RegionDecoderKernel::new(&mut records);
    owner.bind_numerics(&mut decoder.numerics);
    owner.with_call(|| {
        for (policy, expire, expected) in [
            (SupplementPolicy::Ignore, true, Some("96385074")),
            (SupplementPolicy::ReadIfFound, true, Some("96385074")),
            (SupplementPolicy::Require2, true, None),
            (SupplementPolicy::Require2, false, Some("9638507405")),
        ] {
            decoder.set_symbologies(SymbologySelection { enabled: requested,
                ean_upc: EanUpcOptions { subtypes: EanUpcSubtypeSet::ALL, supplement: policy },
                ..requested.into() });
            decoder.oriented[..8].copy_from_slice(&primary.corners);
            for (i, fraction) in [0.35, 0.65].into_iter().enumerate() {
                assert!(decoder._sample(pixels, width, height, stride, fraction, 0., deadline));
                assert!(decoder._line(&records, pixels, width, height, stride, deadline));
                decoder._append_line(i as i64, fraction);
            }
            let mut checks = 0;
            let fitted = decoder._fit(&records, 0, 2, 2, width, height, pixels, stride, deadline,
                false, || {
                    checks += 1;
                    !expire || checks < 12
                });
            assert_eq!(fitted, expected.is_some());
            assert_eq!(decoder.region_complete, !expire || policy == SupplementPolicy::Ignore);
            if policy == SupplementPolicy::Ignore {
                assert_eq!(checks, 0, "Ignore must not enter the optical probe");
            } else if expire {
                assert!(checks >= 12, "the original optical work reached the controlled cutoff");
            }
            if let Some(text) = expected {
                let record = decoder.record.get(&records).borrow();
                assert_eq!(record.text, text);
                let paired = text.len() > 8;
                assert_eq!(record.ean_upc_info.unwrap().supplement_length, if paired { 2 } else { 0 });
                let corners = test_images::rectangle(primary.left as usize, primary.top as usize,
                    if paired { end } else { primary.right as usize }, primary.bottom as usize);
                assert!(test_images::body_iou(record.corners[..8].try_into().unwrap(), &corners) >= 0.90);
            }
        }
    });
    decoder.numerics.close(&records);
}
