// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

use super::{decoding_json, require};
use barry::{DataBarLayout, DataBarLinkage, DecodeOptions, Region, RegionDecoder, SymbologySet};

// Independent Zint 2.15.0 module bank for ISO/IEC 24723's Limited example,
// with primary 13112345678906 and upper [17]010615[10]A123456.
const ROWS: [u128; 6] = [
    0x3c5b14c7d33ba79dd340, 0x27c695c7bd7a7b9dd740, 0x26681587237bde51d640,
    0x3c541485dbf399c9d440, 0x182a6756a6578b34e00, 0x2e7d598a959a874cb0a0,
];
const HEIGHTS: [usize; 6] = [2, 2, 2, 2, 1, 10];
const TEXT: &str = "01131123456789061701061510A123456";

pub(super) fn supplied(decoder: &mut RegionDecoder) -> Result<(), String> {
    const MODULE: usize = 4;
    const MARGIN: usize = 12;
    const COLUMNS: usize = 79;
    const WIDTH: usize = (COLUMNS + 2 * MARGIN) * MODULE;
    const HEIGHT: usize = (19 + 2 * MARGIN) * MODULE;
    let mut pixels = vec![252; WIDTH * HEIGHT];
    let mut y = MARGIN * MODULE;
    for (word, height) in ROWS.into_iter().zip(HEIGHTS) {
        let end = y + height * MODULE;
        for x in 0..COLUMNS {
            if (word >> (COLUMNS - 1 - x)) & 1 == 0 { continue; }
            let start = (MARGIN + x) * MODULE;
            for yy in y..end {
                pixels[yy * WIDTH + start..yy * WIDTH + start + MODULE].fill(17);
            }
        }
        y = end;
    }
    let region = Region {
        left: 52, top: 48, right: 344, bottom: 124,
        corners: [52., 48., 344., 48., 344., 124., 52., 124.],
    };
    let symbologies = Some(SymbologySet::from_bits(0x8000).ok_or("missing DataBar mask")?.into());
    let result = decoder.decode_regions_gray(&pixels, WIDTH as u32, HEIGHT as u32, WIDTH,
        std::slice::from_ref(&region), DecodeOptions { budget_ms: 0, symbologies }).map_err(|e| e.to_string())?;
    require(result.complete && result.barcodes.len() == 1, "missing DataBar ISO supplied result")?;
    let barcode = &result.barcodes[0];
    require(barcode.symbology == "GS1_DATABAR" && barcode.text == TEXT
        && barcode.votes >= 2 && barcode.votes <= barcode.scanlines && barcode.scanlines <= 21,
        "incorrect DataBar ISO scanner bytes or physical evidence")?;
    let info = barcode.data_bar_info.as_ref().ok_or("missing DataBar ISO metadata")?;
    require(info.layout == DataBarLayout::Limited && info.data_rows == 1 && info.linkage == DataBarLinkage::CcA
        && info.primary_length == 16 && info.secondary_offset == Some(16) && info.extra_packets.is_empty(),
        "incorrect DataBar ISO metadata")?;
    require(decoding_json(&result, 0.0)?.contains(concat!(
        "\"data_bar_info\":{\"layout\":\"LIMITED\",\"data_rows\":1,\"linkage\":\"CC_A\",",
        "\"primary_length\":16,\"secondary_offset\":16,\"extra_packets\":[]}")),
        "incorrect DataBar ISO raw JSON metadata")
}
