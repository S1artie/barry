// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

use super::*;
use crate::algorithm::BarryGray;

// Pinned Zint 2.15.0 physical module banks, excluding outer quiet margins.
// Expected application bytes come from the original input recipes.
const LIMITED: [u128; 6] = [
    0x3c5b14c7d33ba79dd340, 0x27c695c7bd7a7b9dd740, 0x26681587237bde51d640,
    0x3c541485dbf399c9d440, 0x182a6756a6578b34e00, 0x2e7d598a959a874cb0a0,
];
const STACKED_B: [u128; 12] = [
    0x645df748211645, 0x745f94ec8f6745, 0x76579dc9dcf765, 0x665dc82f49e665,
    0x6e5db90a1f66e5, 0x6f5320ebc906f5, 0x6752e1ca306675, 0x775c276c43a775,
    0x319aaaa90c800, 0x4ce644016f3680, 0x29baafc948800, 0xa7645f83237940,
];
const OMNI_B: [u128; 6] = [
    0xd3a3e9dbf5c9dbf29d91ecd22, 0xd32f3b93b9e9d23239ebe6d62, 0xd1390b9da189922ee1dc66d72,
    0xd1bd0cda72099b84ed8874d7a, 0x319aaaa90c9626e81537210, 0x4ce644016f369d917e0c8de5,
];

struct Raster {
    pixels: Vec<u8>,
    size: [usize; 2],
    map: [f64; 9],
    first_row: Vec<u8>,
}

impl Raster {
    fn new(words: &[u128], width: usize, heights: &[usize], primary_x: usize, primary_row: usize,
           upper_offset: usize, uncorrectable: bool, unlink_y: bool) -> Self {
        let pitch = 4;
        let margin = 12;
        let size = [(width + 2 * margin) * pitch, (heights.iter().sum::<usize>() + 2 * margin) * pitch];
        let mut pixels = vec![252; size[0] * size[1]];
        let mut y = margin;
        let mut primary_y = 0;
        for (i, (&word, &rows)) in words.iter().zip(heights).enumerate() {
            if i == primary_row {
                primary_y = y;
            }
            let upper = i + 1 < primary_row;
            for x in 0..width {
                // Only data words in the 3-column CC-A, keeping the centre,
                // right RAP and stop unchanged. More erasures than parity.
                let is_codeword = (1..18).contains(&x) || (28..62).contains(&x);
                let black = (!upper || (!unlink_y && !(uncorrectable && is_codeword)))
                    && ((word >> (width - 1 - x)) & 1) != 0;
                if black {
                    let start = (margin + x + if upper {upper_offset} else {0}) * pitch;
                    for row in y * pitch..(y + rows) * pitch {
                        pixels[row * size[0] + start..row * size[0] + start + pitch].fill(17);
                    }
                }
            }
            y += rows;
        }
        let primary_width = if width == 56 {50} else {width - primary_x};
        let first_row = (0..primary_width).map(|x| {
            (words[primary_row] >> (width - 1 - primary_x - x) & 1) as u8
        }).collect();
        let p = pitch as f64;
        let map = [p, 0., ((margin + primary_x) * pitch) as f64,
                   0., p, (primary_y * pitch) as f64, 0., 0., 1.];
        Self { pixels, size, map, first_row }
    }

    fn image(&self) -> MatrixImage<'_> {
        MatrixImage { pixels: BarryGray::new(&self.pixels), width: self.size[0] as i64,
                      height: self.size[1] as i64, stride: self.size[0] as i64 }
    }

    fn search(&self, layout: DataBarLayout, with_data: bool, deadline: f64) -> Resolution {
        let anchor = Anchor { map: &self.map, first_row: &self.first_row, layout, threshold: 128. };
        let mut decoder = with_data.then(component::Decoder::new);
        resolve(self.image(), &anchor, decoder.as_mut(), deadline)
    }
}

#[test]
fn reads_linked_cc_sizes_of_two_three_and_four_columns() {
    let examples = [
        (Raster::new(&LIMITED, 79, &[2, 2, 2, 2, 1, 10], 0, 5, 0, false, false), DataBarLayout::Limited,
         Mode::A, [1., -9., 73., -1.]),
        (Raster::new(&STACKED_B, 56, &[2, 2, 2, 2, 2, 2, 2, 2, 1, 5, 1, 7], 0, 9, 0, false, false),
         DataBarLayout::Stacked, Mode::B, [1., -17., 56., -1.]),
        (Raster::new(&OMNI_B, 100, &[2, 2, 2, 2, 1, 33], 4, 5, 0, false, false),
         DataBarLayout::OmnidirectionalOrTruncated, Mode::B, [-4., -9., 95., -1.]),
    ];
    for (raster, layout, mode, bounds) in examples {
        let Resolution::Located { upper, secondary: Some(payload) } = raster.search(layout, true, f64::INFINITY)
        else { panic!("missing linked {layout:?} / {mode:?}") };
        assert_eq!(upper.mode, mode);
        assert_eq!(upper.bounds, bounds);
        assert_eq!(payload.bytes(), b"1701061510A123456");
    }
}

#[test]
fn databar_linked_reading_is_per_request_for_scan_and_supplied() {
    use crate::{Barcode, DataBarLinkage, DataBarSubtype, DataBarSubtypeSet, DecodeOptions,
        ExecutionOptions, LocalizationOptions, Pdf417SubtypeSet, Region, RegionDecoder, ScanOptions,
        Scanner, Symbology, SymbologySelection, SymbologySet};
    use crate::algorithm::{BarryRegionInputs, RecordPool, RegionDecoderKernel};
    use crate::pdf417::test_images::body_iou;

    fn check(whole: &[Barcode], primary: &[Barcode], layout: DataBarLayout, linkage: DataBarLinkage,
             primary_text: &str, region: &Region) {
        let [whole] = whole else { panic!("expected one combined {layout:?} result: {whole:?}") };
        let [primary] = primary else { panic!("expected one primary-only {layout:?} result: {primary:?}") };
        let combined_info = whole.data_bar_info.as_ref().unwrap();
        let primary_info = primary.data_bar_info.as_ref().unwrap();
        assert_eq!((combined_info.layout, combined_info.linkage, combined_info.data_rows), (layout, linkage, 1));
        assert_eq!(combined_info.secondary_offset, Some(16));
        assert_eq!(&whole.text[..16], primary_text);
        assert_eq!(&whole.text[16..], "1701061510A123456");
        assert_eq!((primary_info.layout, primary_info.linkage, primary_info.data_rows),
            (layout, DataBarLinkage::LinkedUnread, 1));
        assert_eq!((primary_info.primary_length, primary_info.secondary_offset), (16, None));
        assert!(primary_info.extra_packets.is_empty());
        assert_eq!(primary.text.as_bytes(), primary_text.as_bytes());
        assert_eq!((primary.votes, primary.scanlines), (whole.votes, whole.scanlines));
        assert!(body_iou(&primary.corners, region) >= 0.80, "{primary:?} vs {region:?}");
        assert!(primary.top > whole.top);
    }

    let available = std::thread::available_parallelism().unwrap().get();
    for participants in 1..=available.min(2) {
        let execution = ExecutionOptions { max_participants: participants };
        let mut scanner = Scanner::with_execution_options(execution).unwrap();
        let mut owner = RegionDecoder::with_execution_options(execution).unwrap();
        assert_eq!(scanner.execution_info().participant_limit, participants);
        for (raster, height, subtype, layout, linkage, primary_text) in [
            (Raster::new(&LIMITED, 79, &[2, 2, 2, 2, 1, 10], 0, 5, 0, false, false), 10.,
                DataBarSubtype::Limited, DataBarLayout::Limited, DataBarLinkage::CcA, "0113112345678906"),
            (Raster::new(&OMNI_B, 100, &[2, 2, 2, 2, 1, 33], 4, 5, 0, false, false), 33.,
                DataBarSubtype::Truncated, DataBarLayout::OmnidirectionalOrTruncated, DataBarLinkage::CcB, "0113112345678906"),
        ] {
            let (left, top) = (raster.map[2], raster.map[5]);
            let right = left + raster.first_row.len() as f64 * raster.map[0];
            let bottom = top + height * raster.map[4];
            let region = Region { corners: [left, top, right, top, right, bottom, left, bottom],
                left: left as u32, top: top as u32, right: right as u32, bottom: bottom as u32 };
            let request = SymbologySelection {
                enabled: SymbologySet::EMPTY.with(Symbology::Gs1DataBar).with(Symbology::Pdf417),
                databar_subtypes: DataBarSubtypeSet::EMPTY.with(subtype),
                pdf417_subtypes: Pdf417SubtypeSet::EMPTY,
                ..SymbologySelection::default()
            };
            let (w, h, stride) = (raster.size[0] as u32, raster.size[1] as u32, raster.size[0]);
            let mut scan = |symbologies| scanner.scan_gray(&raster.pixels, w, h, stride,
                ScanOptions { symbologies: Some(symbologies), ..ScanOptions::default() }).unwrap().barcodes;
            let mut supplied = |symbologies| owner.decode_regions_gray(&raster.pixels, w, h, stride,
                std::slice::from_ref(&region), DecodeOptions { budget_ms: 0, symbologies: Some(symbologies) })
                .unwrap().barcodes;
            let off = SymbologySelection { databar_read_linked_component: false, ..request };
            let on = SymbologySelection { databar_read_linked_component: true, ..request };
            for run in [&mut scan as &mut dyn FnMut(_) -> _, &mut supplied] {
                let combined = run(request);
                let snapshot = combined.clone();
                let primary = run(off);
                let restored = run(on);
                check(&combined, &primary, layout, linkage, primary_text, &region);
                assert_eq!(combined, snapshot);
                assert_eq!(restored, snapshot);
            }
            if participants == 1 {
                // Public one-participant owners are still bound to actors. Exercise the
                // unbound supplied kernel separately on the same physical raster.
                let mut records = RecordPool::new();
                let mut kernel = RegionDecoderKernel::new(&mut records);
                let mut inputs = BarryRegionInputs::new(&mut records);
                inputs.set(&records, 0, &region.corners);
                let mut run = |selection| {
                    kernel.set_symbologies(selection);
                    let count = kernel.decode(&records, BarryGray::new(&raster.pixels), w.into(), h.into(),
                        stride as i64, inputs.slots, 1, f64::INFINITY, false);
                    crate::own_barcodes(&records, &kernel, count as usize, w, h)
                };
                let combined = run(request);
                let primary = run(off);
                check(&combined, &primary, layout, linkage, primary_text, &region);
                assert_eq!(run(on), combined);
            }
            let regions = |scanner: &mut Scanner, selection| scanner.find_regions_gray(&raster.pixels, w, h, stride,
                LocalizationOptions { symbologies: Some(selection), ..LocalizationOptions::default() })
                .unwrap().regions;
            assert_eq!(regions(&mut scanner, request), regions(&mut scanner, off));

            // The same upper/separator without a valid primary must not be treated as DataBar.
            let mut upper_only = raster.pixels;
            upper_only[top as usize * stride..].fill(252);
            assert!(scanner.scan_gray(&upper_only, w, h, stride, ScanOptions { symbologies: Some(off),
                ..ScanOptions::default() }).unwrap().barcodes.is_empty());
            assert!(owner.decode_regions_gray(&upper_only, w, h, stride, &[region],
                DecodeOptions { budget_ms: 0, symbologies: Some(off) }).unwrap().barcodes.is_empty());
        }

        // Standalone writer pattern used by the independent fixed-reader tests.
        let standalone = Raster::new(&[0x51105c01773a9bb97f1c699d], 96, &[33], 0, 0, 0, false, false);
        let (w, h, stride) = (standalone.size[0] as u32, standalone.size[1] as u32, standalone.size[0]);
        let selection = SymbologySelection { enabled: SymbologySet::EMPTY.with(Symbology::Gs1DataBar),
            databar_read_linked_component: false, ..SymbologySelection::default() };
        let result = scanner.scan_gray(&standalone.pixels, w, h, stride,
            ScanOptions { symbologies: Some(selection), ..ScanOptions::default() }).unwrap();
        let [barcode] = result.barcodes.as_slice() else { panic!("missing standalone primary") };
        let info = barcode.data_bar_info.as_ref().unwrap();
        assert_eq!(barcode.text, "0101234567890128");
        assert_eq!((info.linkage, info.primary_length, info.secondary_offset), (DataBarLinkage::Standalone, 16, None));
        assert!(info.extra_packets.is_empty());
    }
}

#[test]
fn intact_raps_cannot_replace_parity_or_association() {
    let separator_damage = |shift, corrupted, cropped| {
        Raster::new(&LIMITED, 79, &[2, 2, 2, 2, 1, 10], 0, 5, shift, corrupted, cropped)
    };
    let at = |r: &Raster, with_data| r.search(DataBarLayout::Limited, with_data, f64::INFINITY);
    let bad_parity = separator_damage(0, true, false);
    assert!(matches!(at(&bad_parity, false), Resolution::Located { secondary: None, .. }));
    assert!(matches!(at(&bad_parity, true), Resolution::Absent));
    assert!(matches!(at(&separator_damage(7, false, false), true), Resolution::Absent));
    assert!(matches!(at(&separator_damage(0, false, true), true), Resolution::Absent));
    assert!(matches!(separator_damage(0, false, false).search(DataBarLayout::Limited, true, -1.), Resolution::Deadline));
}

#[test]
fn two_valid_uppers_on_distinct_sample_grids_are_not_arbitrarily_selected() {
    // Interleave two independently valid banks in the same primary-relative
    // window. The second CC-A bank uses the independent ]e1 witness at a
    // different row pitch; both sets of row centers must still read.
    let mut raster = Raster::new(&LIMITED, 79, &[2, 2, 2, 2, 1, 10], 0, 5, 0, false, false);
    let second = [[0xf5dc, 0xf9a2, 0xc0b9], [0x9c0b, 0x8e2c, 0x9ea0],
                  [0xb9f7, 0xd38f, 0xa050], [0xe273, 0xbede, 0xfddb]];
    for (row, replacements) in second.into_iter().enumerate() {
        let y = raster.map[5] as usize - (46 - 12 * row);
        for x in 0..79 {
            let mut bit = LIMITED[row] >> (78 - x) & 1;
            for (start, word) in [1, 28, 45].into_iter().zip(replacements) {
                if (start..start + 17).contains(&x) {
                    bit = (word << 1) >> (16 - (x - start)) & 1;
                }
            }
            let start = 48 + 4 * x;
            for scan in [y - 1, y] {
                let at = scan * raster.size[0] + start;
                raster.pixels[at..at + 4].fill(if bit == 0 { 252 } else { 17 });
            }
        }
    }
    let anchor = Anchor { map: &raster.map, first_row: &raster.first_row,
        layout: DataBarLayout::Limited, threshold: 128. };
    let layout = component::layouts(3).find(|shape| shape.mode == Mode::A && shape.rows == 4).unwrap();
    let read_at = |top| {
        evaluated(raster.image(), &anchor, Upper { bounds: [1., top, 73., -1.], mode: Mode::A, rows: 4 },
            layout, 1., 0., Some(&mut component::Decoder::new()), f64::INFINITY).unwrap().unwrap()
    };
    assert_eq!(read_at(-9.).bytes(), b"1701061510A123456");
    let other = read_at(-13.);
    assert_eq!(other.bytes(), b"");
    assert_eq!(other.extra_packets().collect::<Vec<_>>(), vec![("]e1", b"2112".as_slice())]);
    assert!(matches!(raster.search(DataBarLayout::Limited, true, f64::INFINITY), Resolution::Ambiguous));

    use crate::{DataBarLinkage, DecodeOptions, Region, RegionDecoder, Symbology, SymbologySet};
    let top = raster.map[5];
    let region = Region { corners: [52., top, 344., top, 344., top + 40., 52., top + 40.],
        left: 0, top: 0, right: 0, bottom: 0 };
    let options = DecodeOptions { budget_ms: 0,
        symbologies: Some(SymbologySet::EMPTY.with(Symbology::Gs1DataBar).into()) };
    let result = RegionDecoder::new().decode_regions_gray(&raster.pixels,
        raster.size[0] as u32, raster.size[1] as u32, raster.size[0], std::slice::from_ref(&region), options).unwrap();
    let [barcode] = result.barcodes.as_slice() else { panic!("expected one verified primary") };
    assert_eq!(barcode.text, "0113112345678906");
    assert_eq!(barcode.corners, region.corners);
    let info = barcode.data_bar_info.as_ref().unwrap();
    assert_eq!(info.linkage, DataBarLinkage::LinkedUnread);
    assert_eq!(info.secondary_offset, None);
    assert!(info.extra_packets.is_empty());
}

#[test]
fn primary_join_uses_only_the_standard_prefix_lengths() {
    assert_eq!(join_with_gs(b"0113112345678906"), Some(false));
    assert_eq!(join_with_gs(b"10ABC"), Some(true));
    assert_eq!(join_with_gs(b"10ABC\x1d17010615"), Some(false));
    assert_eq!(join_with_gs(b"01131123456789061701061510ABC"), Some(true));
    assert_eq!(join_with_gs(b"01"), None);
}
