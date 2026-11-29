// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

//! Frozen row-major module vectors. Model 1: independent Annex M writer
//! cross-read by pinned ZXing-C++; Micro: pinned Zint 2.15.0; Model 2: Segno.
//! Mutations change observations only and never use the production encoder,
//! error correction, placement or masking to manufacture expected results.

use super::{QrMatrixDecoder, physical};
use crate::{QrSubtype, QrSubtypeSet};

const MODEL1: &str = "fefbfc16906e9ebb7575dba42ec11507faafe01c00465a5ce385e7b0b4c98a05e4d500685bf9ca9051a0ba0d05d287ae9cb9051a8fe0d08";
const MODEL2: &str = "fe5bfc10106ea4bb7535dbaaaec17907faafe01800be13e44af3f0eada533c306c91004493f8d2d05436bad4a5d7f22ea2c1043cafe8920";
const MODEL1_LOW: &str = "fe9bfc16106e88bb7495dbaaaec14507faafe0120017ef9d4e667584571022ec76ed806663fa44b0522eba6e8dd6642e845b04224fe6e88";
const MODEL1_MIXED: &str = concat!(
    "fe30ae3fc108a1906ea2742bb74d51d5dbadab52ec17309907faaaaafe009ec900bb9460da688ed995acebc7c5120f8c904d64abba67",
    "0e41c8178e527d039a16dda12ae3e0f0e81d9cbb3c8df11aee3c6c90053f7609400b259a256cae7c738109c9bd1668bbc880725caab",
    "fb447d890473dd31ba9de0aa5d61dc91aeb07109f0420c020fec7e7ca8",
);
const MODEL1_APPEND: &str = concat!(
    "fecebfc114906eaccbb74ad5dba66aec150907faaafe00b9005231128acca571a7a5bbb992d0e996e9c4ca5589fa4b52992d4b416a",
    "8048a43f9ba5b04992cba116add48a66e9ba4b0590acfe17928",
);
const MODEL1_HIGH: &str = concat!(
    "fec654aae47bfc14205e4820d06e86ead30e34bb755815d873b5dba9aa6c49a02ec17cd29febe907faaaaaaaaaafe00d139d774b00e",
    "3658f7fce81dbe3a4b7adde96dba14640c117e1eb4aa7cd5df045fbef34938ccaaaf84bfe4b0f888c9ee7bffe1738a83093d725c01",
    "e13a8bd484ee32ff7ad90f91752e2e642613223c8a210ada55d98a7cfb1de6c58e4a0c6d175f7d2ec79dac6b17b401d0ba32fde36",
    "f347d379fcc8a963833ebb19d6699e18e885a4726067952751fa1cee8f95b945eed07b006a515ac4d923ffeb0333d4b34b935933193",
    "e2882a72ec4cc6de9fa1da52b79864685b817abb2428944f1e05fe234bedbdacac85ad32b88dc737ee8d1955a522d09dedc5d22fb1",
    "6a251f1184ee5277e079d058e4ac98028d1723bd1a653df96599bfe4ce32aec5880714584987513fab6c10b917bf04a9961379eb7b",
    "a441733fc88add0a0f62c76c72eb41f0ab3b133055d0d0c09090fef0f9fd7c7aa8",
);
const MICRO1: &str = "feb05ae85d5ba504bf8007c46f66e50";
const MICRO2: &str = "feac10ae9d75eba3413bfa6000e2d815f87e898f9d0";
const MICRO3: &str = "feab047ee915d36ba7705a7fb800178cf4577a16115ded160114b50a0";
const MICRO4_KANJI: &str = "feaac162ae8997586bab4c12dbf9520079beed3dc5a158c3e609ee6102c760ba42f8d37a0";
const MICRO4_LOW: &str = "feaac13daeb437402ba0cc1063f8a400f2925485bcb915cb100b48e110726ca4b8f289d60";

fn body(hex: &str, size: usize) -> Vec<i64> {
    assert_eq!(hex.len(), (size * size).div_ceil(4));
    hex.chars()
        .flat_map(|c| (0..4).rev().map(move |shift| ((c.to_digit(16).unwrap() >> shift) & 1) as i64))
        .take(size * size)
        .collect()
}

fn text(decoder: &QrMatrixDecoder) -> Vec<u8> {
    decoder.utf8[..decoder.utf8_length as usize].iter().map(|&b| b as u8).collect()
}

fn format_cells(n: usize, second: bool) -> [(usize, usize); 15] {
    if second {
        std::array::from_fn(|i| if i < 8 { (n - 1 - i, 8) } else { (8, n - 15 + i) })
    } else {
        [(8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8),
         (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8)]
    }
}

fn put_format(matrix: &mut [i64], n: usize, second: bool, word: i64) {
    for (i, (x, y)) in format_cells(n, second).into_iter().enumerate() {
        matrix[y * n + x] = if word < 0 { -1 } else { (word >> i) & 1 };
    }
}

#[test]
fn qr_physical_ids_are_detected_before_selection_and_reset_on_reuse() {
    let mut decoder = QrMatrixDecoder::new();
    for (wire, n, hex) in [(1, 21, MODEL1), (2, 21, MODEL2), (3, 11, MICRO1)] {
        let source = body(hex, n);
        for bits in 0..=7 {
            decoder.set_subtypes(QrSubtypeSet::from_bits(bits).unwrap());
            let selected = bits & (1 << (wire - 1)) != 0;
            assert_eq!(decoder.decode_matrix(&source, n as i64, f64::INFINITY), selected, "id {wire}, request {bits}");
            assert_eq!(decoder.subtype, if selected { wire } else { 0 });
            assert_eq!(text(&decoder), if selected { &b"12345"[..] } else { &[] });
        }
    }
    assert!(!decoder.decode_matrix(&body(MICRO1, 11), 11, f64::NEG_INFINITY));
    assert_eq!((decoder.subtype, decoder.utf8_length, decoder.stop_code, decoder.complete), (0, 0, 1, false));
}

#[test]
fn qr_full_format_conflict_overlap_tie_and_one_good_copy() {
    let mut decoder = QrMatrixDecoder::new();
    let mut source = body(MODEL1, 21);
    // Model 1-M mask 2 and Model 2-M mask 2, each individually exact.
    put_format(&mut source, 21, true, 0x5e7c);
    assert_eq!(physical::full_format(21, |x, y| source[(y * 21 + x) as usize]), None);
    assert!(!decoder.decode_matrix(&source, 21, f64::INFINITY));
    // Both copies equally near Model 1 format 0x224b and Model 2 format
    // 0x40ce (three hard errors each); V1's extension cannot break the tie.
    put_format(&mut source, 21, false, 0x22ce);
    put_format(&mut source, 21, true, 0x22ce);
    assert_eq!(physical::full_format(21, |x, y| source[(y * 21 + x) as usize]), None);
    assert!(!decoder.decode_matrix(&source, 21, f64::INFINITY));
    put_format(&mut source, 21, false, 0x224b);
    put_format(&mut source, 21, true, -1);
    assert!(decoder.decode_matrix(&source, 21, f64::INFINITY));
    assert_eq!((decoder.subtype, decoder.mask, decoder.level), (QrSubtype::Model1 as i64, 2, 1));
}

#[test]
fn qr_model1_modes_append_and_wide_sequential_blocks() {
    let mut decoder = QrMatrixDecoder::new();
    for (n, hex, expected) in [(33, MODEL1_MIXED, "0123M1+$jis:ｶﾅ漢字"), (25, MODEL1_APPEND, "TAIL")] {
        assert!(decoder.decode_matrix(&body(hex, n), n as i64, f64::INFINITY), "diagnostic {}", decoder.error_code);
        assert_eq!(text(&decoder), expected.as_bytes());
    }
    assert_eq!((decoder.sequence_index, decoder.sequence_count, decoder.sequence_parity), (1, 2, 0x33));
    let n = 53;
    let mut high = body(MODEL1_HIGH, n);
    // Remove one bit in a different data codeword in each 34+68 block.
    for (x, y) in [(51, 45), (45, 19), (37, 45)] {
        high[y * n + x] ^= 1;
    }
    // Both the regular and earlier Annex M extension patterns carry no data.
    for top in [17, 25, 33, 41] {
        for at in [top, top + 3] {
            high[at * n + n - 2] ^= 1;
            high[(n - 2) * n + at] ^= 1;
        }
    }
    let mirror_inverted: Vec<_> = (0..n * n).map(|i| high[(i % n) * n + i / n] ^ 1).collect();
    assert!(decoder.decode_matrix(&mirror_inverted, n as i64, f64::INFINITY), "diagnostic {}", decoder.error_code);
    assert_eq!((decoder.version, decoder.level, decoder.mask, decoder.corrected_codewords), (9, 3, 6, 3));
    assert_eq!(text(&decoder), b"Three data blocks share no correction state. Three data blocks share no correction state. ");
}

#[test]
fn qr_micro_layouts_short_word_and_detection_only() {
    let mut decoder = QrMatrixDecoder::new();
    for (n, hex, version, level, mask, expected) in [
        (11, MICRO1, 1, 4, 0, "12345"),
        (13, MICRO2, 2, 1, 1, "QR+42"),
        (15, MICRO3, 3, 1, 2, "M3 SHORT+42"),
        (17, MICRO4_KANJI, 4, 2, 2, "日本語"),
    ] {
        assert!(decoder.decode_matrix(&body(hex, n), n as i64, f64::INFINITY), "M{version} diagnostic {}", decoder.error_code);
        assert_eq!((decoder.version, decoder.level, decoder.mask, decoder.corrected_codewords), (version, level, mask, 0));
        assert_eq!(text(&decoder), expected.as_bytes());
    }
    for (x, y) in [(9, 9), (8, 9)] {
        let mut damaged = body(MICRO1, 11);
        damaged[y * 11 + x] ^= 1;
        assert!(!decoder.decode_matrix(&damaged, 11, f64::INFINITY));
        assert_eq!((decoder.error_code, decoder.utf8_length), (4, 0));
    }
    // Valid RS for A3 DA D0 → C3 DA D0 (numeric count 5 → 6), but six
    // digits need 23 bits and Micro M1 only stores 20. It must fail parsing.
    assert!(!decoder.decode_matrix(&body("feb05ae85d5ba504bf8007c46922080", 11), 11, f64::INFINITY));
    assert_eq!((decoder.error_code, decoder.utf8_length), (5, 0));

    let mut damaged = body(MICRO2, 13);
    for y in 1..=3 {
        damaged[y * 13 + 8] ^= 1;
    }
    assert!(decoder.decode_matrix(&damaged, 13, f64::INFINITY));
    damaged[4 * 13 + 8] ^= 1;
    assert!(!decoder.decode_matrix(&damaged, 13, f64::INFINITY));
}

#[test]
fn qr_model1_and_micro_reserve_parity_from_misdecodes() {
    let mut decoder = QrMatrixDecoder::new();
    let mut model1 = body(MODEL1_LOW, 21);
    for y in [17, 13] {
        model1[y * 21 + 19] ^= 1;
    }
    assert!(decoder.decode_matrix(&model1, 21, f64::INFINITY));
    assert_eq!(decoder.corrected_codewords, 2);
    model1[9 * 21 + 19] ^= 1;
    assert!(!decoder.decode_matrix(&model1, 21, f64::INFINITY));

    let mut micro = body(MICRO4_LOW, 17);
    for y in [16, 12, 8] {
        micro[y * 17 + 16] ^= 1;
    }
    assert!(decoder.decode_matrix(&micro, 17, f64::INFINITY));
    assert_eq!(decoder.corrected_codewords, 3);
    micro[4 * 17 + 16] ^= 1;
    assert!(!decoder.decode_matrix(&micro, 17, f64::INFINITY));
    micro[4 * 17 + 16] = -1;
    micro[8 * 17 + 16] = -1;
    assert!(decoder.decode_matrix(&micro, 17, f64::INFINITY));
    assert_eq!(text(&decoder), b"ABCDEF12");
}
