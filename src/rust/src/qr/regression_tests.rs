// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//
//! Independent matrix, parser and correction regression controls. Tests exercise malformed input, metadata copies, orientation/polarity, erasures and output reuse without changing the frozen vector facts.

//! Consumer-visible matrix/payload regressions migrated from test_qr_scalar.py.
//! Matrix facts were made by Segno/qrcode; parser bits and published RS words
//! are independent ISO18004/Thonky facts, never production table encodings.
use super::matrix::QrMatrixDecoder;

struct Vector {
    name: &'static str,
    size: usize,
    version: i64,
    level: i64,
    mask: i64,
    text: &'static str,
    hex: &'static str,
}
include!("regression_vectors.rs");

/// Look up a named immutable regression fact, failing the test if the expected control is absent.
fn vector(name: &str) -> &'static Vector {
    VECTORS.iter().find(|v| v.name == name).unwrap()
}
/// Expand hexadecimal frozen module bits into a row-major matrix, truncating only unused final nibble padding.
fn matrix(v: &Vector) -> Vec<i64> {
    let mut result = Vec::with_capacity(v.size * v.size);
    for c in v.hex.bytes() {
        let n = match c {
            b'0'..=b'9' => c - b'0',
            b'a'..=b'f' => c - b'a' + 10,
            _ => panic!("invalid fixture hex"),
        };
        for shift in (0..4).rev() {
            if result.len() < v.size * v.size {
                result.push(((n >> shift) & 1) as i64);
            }
        }
    }
    assert_eq!(result.len(), v.size * v.size);
    result
}
/// Copy the active integer-valued UTF-8 prefix into an independent byte snapshot for assertions across reuse.
fn output(d: &QrMatrixDecoder) -> Vec<u8> {
    d.utf8[..d.utf8_length as usize]
        .iter()
        .map(|&v| v as u8)
        .collect()
}
/// Assert successful decoding, expected metadata/text and preservation of the caller's input matrix.
fn accept(d: &mut QrMatrixDecoder, body: &[i64], v: &Vector) {
    let before = body.to_vec();
    assert!(
        d.decode_matrix(body, v.size as i64, f64::INFINITY),
        "{} diagnostic {}",
        v.name,
        d.error_code
    );
    assert_eq!(output(d), v.text.as_bytes(), "{}", v.name);
    assert_eq!((d.version, d.level, d.mask), (v.version, v.level, v.mask));
    assert!(d.complete);
    assert_eq!((d.stop_code, d.error_code), (0, 0));
    assert_eq!(body, before);
}
/// Construct an independent reflected/rotated/inverted matrix to exercise decoder orientation handling.
fn transform(body: &[i64], n: usize, mirror: bool, rotations: usize, invert: bool) -> Vec<i64> {
    let mut result = vec![0; n * n];
    for y in 0..n {
        for x in 0..n {
            let (mut yy, mut xx) = (y, if mirror { n - 1 - x } else { x });
            for _ in 0..rotations {
                (yy, xx) = (n - 1 - xx, yy);
            }
            let value = body[y * n + x];
            result[yy * n + xx] = if invert && value >= 0 {
                value ^ 1
            } else {
                value
            };
        }
    }
    result
}
/// Return coordinates for both physical format or version metadata copies used by corruption controls.
fn metadata(n: usize, version: bool) -> [Vec<(usize, usize)>; 2] {
    if version {
        let first: Vec<_> = (0..6)
            .flat_map(|y| (0..3).map(move |x| (y, n - 11 + x)))
            .collect();
        let second = first.iter().map(|&(y, x)| (x, y)).collect();
        [first, second]
    } else {
        let mut first: Vec<_> = [0, 1, 2, 3, 4, 5, 7, 8].iter().map(|&y| (y, 8)).collect();
        first.extend([7, 5, 4, 3, 2, 1, 0].iter().map(|&x| (8, x)));
        let mut second: Vec<_> = (n - 8..n).rev().map(|x| (8, x)).collect();
        second.extend((n - 7..n).map(|y| (y, 8)));
        [first, second]
    }
}
/// Regression control for independent all versions levels masks and original tail controls. Uses independent snapshots and explicit assertions rather than altering the frozen module facts.
#[test]
fn independent_all_versions_levels_masks_and_original_tail_controls() {
    let mut d = QrMatrixDecoder::new();
    let mut coverage = [[false; 4]; 40];
    let mut masks = [false; 8];
    for v in VECTORS {
        accept(&mut d, &matrix(v), v);
        assert_eq!(d.corrected_codewords, 0);
        coverage[v.version as usize - 1][v.level as usize] = true;
        masks[v.mask as usize] = true;
    }
    assert!(coverage.iter().all(|levels| levels.iter().all(|&v| v)));
    assert!(masks.iter().all(|&v| v));
}
/// Regression control for dihedral polarity unknown cells and large small reuse. Uses independent snapshots and explicit assertions rather than altering the frozen module facts.
#[test]
fn dihedral_polarity_unknown_cells_and_large_small_reuse() {
    let mut d = QrMatrixDecoder::new();
    for name in ["qrcode-mask0", "segno-v7-Q", "segno-v40-H"] {
        let v = vector(name);
        for mirror in [false, true] {
            for rotation in 0..4 {
                for invert in [false, true] {
                    accept(
                        &mut d,
                        &transform(&matrix(v), v.size, mirror, rotation, invert),
                        v,
                    );
                    assert_eq!(d.inverted, invert);
                }
            }
        }
    }
    for name in [
        "segno-v40-H",
        "qrcode-mask0",
        "segno-v7-Q",
        "segno-v40-H",
        "qrcode-mask0",
    ] {
        let v = vector(name);
        let mut b = matrix(v);
        b[v.size * v.size - 1] = -1;
        b[0] = -1;
        b[8] = -1;
        accept(&mut d, &transform(&b, v.size, true, 3, true), v);
        assert!(d.inverted);
    }
}
/// Regression control for unused remainder modules are not payload. Uses independent snapshots and explicit assertions rather than altering the frozen module facts.
#[test]
fn unused_remainder_modules_are_not_payload() {
    let mut d = QrMatrixDecoder::new();
    for (version, remainder) in [(2, 7), (14, 3), (21, 4)] {
        let v = VECTORS
            .iter()
            .find(|v| v.version == version && v.level == 0)
            .unwrap();
        let mut b = matrix(v);
        let last = v.size - if version >= 7 { 12 } else { 9 };
        let positions: Vec<_> = (last - 3..=last).flat_map(|y| [(y, 1), (y, 0)]).collect();
        for &(y, x) in &positions[8 - remainder..] {
            b[y * v.size + x] ^= 1;
        }
        accept(&mut d, &b, v);
        assert_eq!(d.corrected_codewords, 0);
    }
}
/// Regression control for metadata mixed bch boundaries missing and conflicting copies. Uses independent snapshots and explicit assertions rather than altering the frozen module facts.
#[test]
fn metadata_mixed_bch_boundaries_missing_and_conflicting_copies() {
    let mut d = QrMatrixDecoder::new();
    for name in ["qrcode-mask0", "segno-v7-Q", "segno-v40-H"] {
        let v = vector(name);
        for version_bits in [false, true] {
            if version_bits && v.version < 7 {
                continue;
            }
            let positions = metadata(v.size, version_bits);
            for (errors, erasures) in [(3, 0), (2, 2), (1, 4), (0, 6), (2, 3), (1, 5), (0, 7)] {
                let mut b = matrix(v);
                for copy in &positions {
                    for &(y, x) in &copy[..errors] {
                        b[y * v.size + x] ^= 1;
                    }
                    for &(y, x) in &copy[errors..errors + erasures] {
                        b[y * v.size + x] = -1;
                    }
                }
                for transformed in [false, true] {
                    let observed = transform(
                        &b,
                        v.size,
                        transformed,
                        if transformed { 3 } else { 0 },
                        transformed,
                    );
                    if 2 * errors + erasures <= 6 {
                        accept(&mut d, &observed, v);
                        assert_eq!(d.corrected_codewords, 0);
                    } else {
                        assert!(!d.decode_matrix(&observed, v.size as i64, f64::INFINITY));
                        assert_eq!(d.utf8_length, 0);
                        assert!(d.complete);
                    }
                }
            }
            for missing in 0..2 {
                let mut b = matrix(v);
                for &(y, x) in &positions[missing] {
                    b[y * v.size + x] = -1;
                }
                for &(y, x) in &positions[1 - missing][..2] {
                    b[y * v.size + x] ^= 1;
                }
                for &(y, x) in &positions[1 - missing][2..4] {
                    b[y * v.size + x] = -1;
                }
                accept(&mut d, &transform(&b, v.size, true, 3, true), v);
            }
        }
    }
    for (name, donor, version_bits) in [
        ("qrcode-mask0", "qrcode-mask7", false),
        ("segno-v7-Q", "segno-v8-Q", true),
    ] {
        let v = vector(name);
        let other = vector(donor);
        let donor_body = matrix(other);
        let positions = metadata(v.size, version_bits);
        let donor_positions = metadata(other.size, version_bits);
        for copy in 0..2 {
            for damaged in [false, true] {
                let mut b = matrix(v);
                for (&(y, x), &(dy, dx)) in positions[copy].iter().zip(&donor_positions[copy]) {
                    b[y * v.size + x] = donor_body[dy * other.size + dx];
                }
                if damaged {
                    let (y, x) = positions[copy][0];
                    b[y * v.size + x] ^= 1;
                    for &(y, x) in &positions[copy][1..5] {
                        b[y * v.size + x] = -1;
                    }
                }
                for transformed in [false, true] {
                    let observed = transform(
                        &b,
                        v.size,
                        transformed,
                        if transformed { 3 } else { 0 },
                        transformed,
                    );
                    assert!(!d.decode_matrix(&observed, v.size as i64, f64::INFINITY));
                    assert!(d.complete);
                    assert_eq!(d.utf8_length, 0);
                    accept(&mut d, &matrix(v), v);
                }
            }
        }
    }
}

/// Render an unsigned test value as a fixed-width binary field.
fn field(value: usize, width: usize) -> String {
    format!("{value:0width$b}")
}
/// Build a byte-mode bitstream with an eight-bit character count for parser controls.
fn byte_segment(bytes: &[u8]) -> String {
    let mut bits = String::from("0100");
    bits.push_str(&field(bytes.len(), 8));
    for &b in bytes {
        bits.push_str(&field(b as usize, 8));
    }
    bits
}
/// Place explicit test bits into corrected-data scratch with the requested capacity; bypass image/RS stages deliberately.
fn parser(bits: &str, capacity: usize) -> QrMatrixDecoder {
    assert!(bits.len() <= capacity * 8);
    let mut bits = bits.to_owned();
    bits.extend(std::iter::repeat_n('0', (capacity * 8 - bits.len()).min(4)));
    while bits.len() % 8 != 0 {
        bits.push('0');
    }
    let mut pad = 236;
    while bits.len() < capacity * 8 {
        bits.push_str(&field(pad, 8));
        pad ^= 253;
    }
    let mut d = QrMatrixDecoder::new();
    d._deadline = f64::INFINITY;
    d._data_count = capacity as i64;
    d.error_code = 5;
    for (i, chunk) in bits.as_bytes().chunks_exact(8).enumerate() {
        d._data[i] = chunk.iter().fold(0, |n, &c| n * 2 + (c - b'0') as i64);
    }
    d
}
/// Parse an explicit segment stream and assert its retained UTF-8 result.
fn parse_text(bits: &str, expected: &str) -> QrMatrixDecoder {
    let mut d = parser(bits, 64);
    assert!(d._parse(1), "diagnostic {}", d.error_code);
    assert_eq!(output(&d), expected.as_bytes());
    d
}
/// Regression control for explicit eci unmarked unicode and split byte runs. Uses independent snapshots and explicit assertions rather than altering the frozen module facts.
#[test]
fn explicit_eci_unmarked_unicode_and_split_byte_runs() {
    for (eci, bytes, expected) in [
        (1, &b"\xff"[..], "ÿ"),
        (3, &b"\xe9"[..], "é"),
        (20, &b"\x8a\xbf\x8e\x9a\xb6"[..], "漢字ｶ"),
        (25, &b"\x00A\xd8\x34\xdd\x1e"[..], "A𝄞"),
        (26, &b"\x00\xc3\xa9\xf0\x9d\x84\x9e"[..], "\0é𝄞"),
        (27, &b"A\x00\n"[..], "A\0\n"),
        (29, &b"\xca\xe9"[..], "书"),
    ] {
        parse_text(
            &(String::from("0111") + &field(eci, 8) + &byte_segment(bytes)),
            expected,
        );
    }
    for (bytes, text) in [
        (&b"\xc3\xa9"[..], "é"),
        (&b"\xc3("[..], "Ã("),
        (&b"\x00\xff "[..], "\0ÿ "),
    ] {
        parse_text(&byte_segment(bytes), text);
    }
    parse_text(
        &(String::from("0111")
            + &field(26, 8)
            + &byte_segment(b"\xf0\x9d")
            + &byte_segment(b"\x84\x9e")),
        "𝄞",
    );
}
/// Regression control for mixed numeric alpha kanji hanzi eci and fnc1 structured append. Uses independent snapshots and explicit assertions rather than altering the frozen module facts.
#[test]
fn mixed_numeric_alpha_kanji_hanzi_eci_and_fnc1_structured_append() {
    let bits = String::from("0001")
        + &field(6, 10)
        + &field(0, 10)
        + &field(123, 10)
        + "0010"
        + &field(2, 9)
        + &field(36 * 45 + 10, 11)
        + "1000"
        + &field(1, 8)
        + &field(9 * 192 + 127, 13)
        + "1101"
        + &field(1, 4)
        + &field(1, 8)
        + &field(36 * 96 + 72, 13)
        + "0111"
        + &field(26, 8)
        + &byte_segment(b"\x00\xc3\xa9");
    parse_text(&bits, "000123 A漢书\0é");
    let alphabet = b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:";
    let source = b"A%%B%C";
    let mut bits = String::from("0011")
        + &field(1, 4)
        + &field(2, 4)
        + &field(0xa5, 8)
        + "01010010"
        + &field(source.len(), 9);
    for pair in source.chunks_exact(2) {
        let a = alphabet.iter().position(|&c| c == pair[0]).unwrap();
        let b = alphabet.iter().position(|&c| c == pair[1]).unwrap();
        bits.push_str(&field(a * 45 + b, 11));
    }
    let d = parse_text(&bits, "A%B\x1dC");
    assert_eq!(
        (
            d.fnc1,
            d.sequence_index,
            d.sequence_count,
            d.sequence_parity
        ),
        (1, 1, 3, 0xa5)
    );
    for indicator in 0..256 {
        let bits = String::from("1001") + &field(indicator, 8) + &byte_segment(b"A\x1dB");
        let mut d = parser(&bits, 64);
        let legal =
            indicator <= 99 || (165..=190).contains(&indicator) || (197..=222).contains(&indicator);
        assert_eq!(d._parse(1), legal, "indicator {indicator}");
        if legal {
            assert_eq!(output(&d), b"A\x1dB");
            assert_eq!((d.fnc1, d.application_indicator), (2, indicator as i64));
        } else {
            assert_eq!(d.error_code, 5);
            assert_eq!(d.utf8_length, 0);
        }
    }
}
/// Regression control for terminators truncation unsupported modes and strict charsets. Uses independent snapshots and explicit assertions rather than altering the frozen module facts.
#[test]
fn terminators_truncation_unsupported_modes_and_strict_charsets() {
    for tail in [
        String::from("00000000"),
        String::from("11111111"),
        String::from("0111") + &field(99, 8),
        byte_segment(b"NOT PAYLOAD"),
    ] {
        parse_text(&(byte_segment(b"A") + "0000" + &tail), "A");
    }
    for (bits, text) in [
        (
            String::from("0001") + &field(3, 10) + &field(123, 10),
            "123",
        ),
        (
            String::from("0001") + &field(5, 10) + &field(123, 10) + &field(45, 7),
            "12345",
        ),
        (String::from("0001") + &field(0, 10), ""),
        (String::from("0001") + &field(2, 10) + &field(12, 7), "12"),
    ] {
        let capacity = bits.len().div_ceil(8);
        let mut d = parser(&bits, capacity);
        assert!(d._parse(1));
        assert_eq!(output(&d), text.as_bytes());
        if bits.len() % 8 != 0 {
            let mut d = parser(&bits, capacity);
            d._data[capacity - 1] |= 1;
            assert!(!d._parse(1));
            assert_eq!(d.error_code, 5);
        }
    }
    for (bits, capacity) in [
        (String::from("0100"), 1),
        (String::from("0001"), 1),
        (String::from("0100") + &field(2, 8) + &field(65, 8), 3),
    ] {
        let mut d = parser(&bits, capacity);
        assert!(!d._parse(1));
        assert_eq!(d.error_code, 5);
    }
    let cases = [
        (
            String::from("0111") + &field(99, 8) + &byte_segment(b"A"),
            6,
        ),
        (
            String::from("0111") + &field(0x8000 | 170, 16) + &byte_segment(b"A"),
            6,
        ),
        (
            String::from("0111") + &field(26, 8) + &byte_segment(b"\xc0\x80"),
            7,
        ),
        (
            String::from("0111") + &field(25, 8) + &byte_segment(b"\xd8\x00"),
            7,
        ),
        (
            String::from("0111") + &field(27, 8) + &byte_segment(b"\x80"),
            7,
        ),
        (String::from("0001") + &field(3, 10) + &field(1000, 10), 5),
        (String::from("0010") + &field(2, 9) + &field(2025, 11), 5),
        (String::from("1101") + &field(0, 4) + &field(1, 8), 5),
        (byte_segment(b"A") + "0101", 5),
        (
            String::from("0011") + &field(3, 4) + &field(2, 4) + &field(0, 8),
            5,
        ),
    ];
    for (bits, error) in cases {
        let mut d = parser(&bits, 64);
        assert!(!d._parse(1));
        assert_eq!(d.error_code, error);
    }
}
/// Regression control for published rs postcorrection syndromes and unequal block deinterleave. Uses independent snapshots and explicit assertions rather than altering the frozen module facts.
#[test]
fn published_rs_postcorrection_syndromes_and_unequal_block_deinterleave() {
    // Thonky worked version1-M HELLO WORLD word, not our encoder output.
    const WORD: [i64; 26] = [
        32, 91, 11, 120, 209, 114, 220, 77, 67, 64, 236, 17, 236, 17, 236, 17, 196, 35, 39, 119,
        235, 215, 231, 226, 93, 23,
    ];
    let mut d = QrMatrixDecoder::new();
    d._deadline = f64::INFINITY;
    for (errors, erasures) in [(0, 0), (5, 0), (0, 10), (3, 4), (1, 8)] {
        d._block[..26].copy_from_slice(&WORD);
        for i in 0..erasures {
            d._erasures[i] = i as i64;
            d._block[i] = 0;
        }
        for i in 0..errors {
            d._block[erasures + i] ^= 0x5b + i as i64;
        }
        assert!(d._correct(26, 10, erasures as i64));
        assert_eq!(&d._block[..26], &WORD);
        assert_eq!(d._block_corrections, (errors + erasures) as i64);
    }
    assert!(!d._correct(26, 10, 11));
    d._block[..26].copy_from_slice(&WORD);
    for i in 0..6 {
        d._block[i] ^= 0x91 + i as i64;
    }
    assert!(!d._correct(26, 10, 0));
    let data: [&[i64]; 4] = [
        &[67, 85, 70, 134, 87, 38, 85, 194, 119, 50, 6, 18, 6, 103, 38],
        &[
            246, 246, 66, 7, 118, 134, 242, 7, 38, 86, 22, 198, 199, 146, 6,
        ],
        &[
            182, 230, 247, 119, 50, 7, 118, 134, 87, 38, 82, 6, 134, 151, 50, 7,
        ],
        &[
            70, 247, 118, 86, 194, 6, 151, 50, 224, 236, 17, 236, 17, 236, 17, 236,
        ],
    ];
    let parity = [
        [
            213, 199, 11, 45, 115, 247, 241, 223, 229, 248, 154, 117, 154, 111, 86, 161, 111, 39,
        ],
        [
            87, 204, 96, 60, 202, 182, 124, 157, 200, 134, 27, 129, 209, 17, 163, 163, 120, 133,
        ],
        [
            148, 116, 177, 212, 76, 133, 75, 242, 238, 76, 195, 230, 189, 10, 108, 240, 192, 141,
        ],
        [
            140, 100, 250, 247, 108, 131, 37, 104, 253, 113, 111, 235, 197, 83, 6, 205, 89, 74,
        ],
    ];
    let mut words = Vec::new();
    for i in 0..16 {
        for block in data {
            if i < block.len() {
                words.push(block[i]);
            }
        }
    }
    for i in 0..18 {
        for block in parity {
            words.push(block[i]);
        }
    }
    d._words[..words.len()].copy_from_slice(&words);
    d._words[0] = 0;
    d._unknown[0] = 1;
    d._words[1] ^= 0x5a;
    // Published 5-Q: 18 parity, four blocks, two short, 15 short data.
    assert!(d._deinterleave(18 | (4 << 5) | (2 << 12) | (15 << 19)));
    let expected: Vec<_> = data.into_iter().flatten().copied().collect();
    assert_eq!(&d._data[..62], expected);
    assert_eq!(d.corrected_codewords, 2);
}
/// Regression control for rs valid illegal mode and failed byte run cannot poison reuse. Uses independent snapshots and explicit assertions rather than altering the frozen module facts.
#[test]
fn rs_valid_illegal_mode_and_failed_byte_run_cannot_poison_reuse() {
    let a = matrix(vector("qrcode-mask3"));
    let k = matrix(vector("segno-kanji"));
    let b = matrix(vector("qrcode-latin1"));
    let mut illegal = a.clone();
    for y in 0..21 {
        for x in 0..21 {
            let reserved = (y < 9 && (x < 9 || x >= 13)) || (y >= 13 && x < 9) || x == 6 || y == 6;
            if !reserved {
                illegal[y * 21 + x] = a[y * 21 + x] ^ k[y * 21 + x] ^ b[y * 21 + x];
            }
        }
    }
    let mut d = QrMatrixDecoder::new();
    assert!(!d.decode_matrix(&illegal, 21, f64::INFINITY));
    assert_eq!(d.utf8_length, 0);
    let bits = byte_segment(&[b'A'; 250]).repeat(2) + "0101";
    let fixture = parser(&bits, 512);
    d._data_count = fixture._data_count;
    d._data[..512].copy_from_slice(&fixture._data[..512]);
    d.error_code = 5;
    d._deadline = f64::INFINITY;
    assert!(!d._parse(1));
    assert_eq!(d.error_code, 5);
    accept(
        &mut d,
        &transform(&b, 21, true, 3, true),
        vector("qrcode-latin1"),
    );
}
/// Regression control for validation expiry output reset and same owner reuse. Uses independent snapshots and explicit assertions rather than altering the frozen module facts.
#[test]
fn validation_expiry_output_reset_and_same_owner_reuse() {
    let mut d = QrMatrixDecoder::new();
    let v = vector("segno-utf8");
    let body = matrix(v);
    accept(&mut d, &body, v);
    let previous = d.utf8_length as usize;
    assert!(!d.decode_matrix(&body, v.size as i64, f64::NEG_INFINITY));
    assert!(!d.complete);
    assert_eq!((d.stop_code, d.error_code), (1, 9));
    assert_eq!(
        (
            d.utf8_length,
            d.version,
            d.level,
            d.mask,
            d.corrected_codewords,
            d.sequence_index
        ),
        (0, 0, -1, -1, 0, -1)
    );
    assert!(d.utf8[..previous].iter().all(|&v| v == 0));
    accept(&mut d, &body, v);
    for invalid in [-2, 2, 3, 1_i64 << 62] {
        let mut b = matrix(vector("qrcode-mask0"));
        b[440] = invalid;
        assert!(!d.decode_matrix(&b, 21, f64::INFINITY));
        assert_eq!(d.error_code, 1);
        assert_eq!(d.utf8_length, 0);
    }
    for (body, size) in [(vec![0; 441], 21), (vec![0; 400], 20), (vec![0; 440], 21)] {
        assert!(!d.decode_matrix(&body, size, f64::INFINITY));
        assert_eq!(d.utf8_length, 0);
    }
    // Expiry at the BCH and structure entry boundaries also invalidates scratch
    // candidates, without a global/mock clock or changing recognition code.
    for name in ["qrcode-mask0", "segno-v7-Q", "segno-v40-H"] {
        let v = vector(name);
        let b = matrix(v);
        accept(&mut d, &b, v);
        d._deadline = f64::NEG_INFINITY;
        assert_eq!(d._bch_copy(0, v.version >= 7), -1);
        assert!(!d.complete);
        assert_eq!((d.stop_code, d.error_code), (1, 9));
        accept(&mut d, &b, v);
        d._deadline = f64::NEG_INFINITY;
        assert!(!d._structure());
        assert!(!d.complete);
        accept(&mut d, &b, v);
    }
}

/// Regression control for published arithmetic charset facts and structure acceptance boundaries. Uses independent snapshots and explicit assertions rather than altering the frozen module facts.
#[test]
fn published_arithmetic_charset_facts_and_structure_acceptance_boundaries() {
    use super::algebra::{barry_core__qr_bch, barry_core__qr_mask};
    use super::tables::{qr_gb2312, qr_gf_exp, qr_gf_log, qr_sjis};
    assert_eq!(
        barry_core__qr_bch(12, 10, 0x537) ^ 0x5412,
        0b110011000101111
    );
    assert_eq!(barry_core__qr_bch(7, 12, 0x1f25), 0x07c94);
    assert_eq!(qr_gf_exp(8), 29);
    assert_eq!(qr_gf_log(29), 8);
    assert_eq!(qr_sjis((0x8a - 0x81) * 189 + 0xbf - 0x40), '漢' as i64);
    assert_eq!(qr_gb2312((0xca - 0xa1) * 94 + 0xe9 - 0xa1), '书' as i64);
    for mask in 0..8 {
        let mut seen = [false; 2];
        for y in 0..12 {
            for x in 0..12 {
                seen[barry_core__qr_mask(mask, x, y) as usize] = true;
            }
        }
        assert_eq!(seen, [true, true]);
    }
    // Independent version1 geometry, not the decoder's reserved-cell table.
    let mut positions = Vec::new();
    for y in 0..21 {
        for x in 0..21 {
            if (y < 8 && (x < 8 || x >= 13))
                || (y >= 13 && x < 8)
                || (y == 6 && (8..13).contains(&x))
                || (x == 6 && (8..13).contains(&y))
                || (y == 13 && x == 8)
            {
                positions.push((y, x));
            }
        }
    }
    assert_eq!(positions.len(), 203);
    let original = matrix(vector("qrcode-mask0"));
    let mut d = QrMatrixDecoder::new();
    d._size = 21;
    d._deadline = f64::INFINITY;
    d._layout(1);
    assert!(d._reserved_indices());
    for (known, errors, accepted) in [
        (99, 0, false),
        (100, 20, true),
        (100, 21, false),
        (203, 40, true),
        (203, 41, false),
        (203, 47, false),
    ] {
        let mut body = vec![-1; 441];
        for (i, &(y, x)) in positions[..known].iter().enumerate() {
            body[y * 21 + x] = original[y * 21 + x] ^ ((i < errors) as i64);
        }
        assert!(d._load_reserved(&body, 0, 0));
        assert_eq!(d._structure(), accepted);
        assert!(d.complete);
    }
}

/// Regression control for nonbinary metadata is never truncated into valid public input. Uses independent snapshots and explicit assertions rather than altering the frozen module facts.
#[test]
fn nonbinary_metadata_is_never_truncated_into_valid_public_input() {
    let mut d = QrMatrixDecoder::new();
    for name in ["qrcode-mask0", "segno-v7-Q"] {
        let v = vector(name);
        for version_bits in [false, true] {
            if version_bits && v.version < 7 {
                continue;
            }
            let positions = metadata(v.size, version_bits);
            let expected = if version_bits {
                v.version
            } else {
                ((v.level ^ 1) << 3) | v.mask
            };
            for copy in 0..2 {
                for (value, count, accepted) in [
                    (2, 3, true),
                    (3, 3, true),
                    (1_i64 << 62, 3, true),
                    (2, 4, false),
                    (3, 4, false),
                    (1_i64 << 62, 4, false),
                    (-9, 6, true),
                    (-9, 7, false),
                ] {
                    let mut body = matrix(v);
                    for &(y, x) in &positions[copy][..count] {
                        body[y * v.size + x] = value;
                    }
                    d._size = v.size as i64;
                    d._deadline = f64::INFINITY;
                    d._cells[..body.len()].copy_from_slice(&body);
                    assert_eq!(
                        d._bch_copy(copy as i64, version_bits),
                        if accepted { expected } else { -1 }
                    );
                    assert!(!d.decode_matrix(&body, v.size as i64, f64::INFINITY));
                    assert_eq!(d.error_code, 1);
                    assert!(d.complete);
                    assert_eq!(d.utf8_length, 0);
                }
            }
            accept(&mut d, &matrix(v), v);
        }
    }
}
