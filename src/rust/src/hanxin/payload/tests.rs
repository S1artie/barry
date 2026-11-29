// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

use super::*;

fn data(bits: &str) -> Vec<u8> {
    let mut out = vec![0; bits.len().div_ceil(8)];
    for (i, bit) in bits.bytes().enumerate() {
        assert!(matches!(bit, b'0' | b'1'));
        out[i / 8] |= (bit - b'0') << (7 - i % 8);
    }
    out
}

#[test]
fn bwipp_gs1_preserves_separators_and_empty_messages() {
    // Pinned upstream Han Xin debugbits fixtures, captured in hanxin-bwipp.json:
    // https://github.com/bwipp/postscriptbarcode/blob/3f2f6f316c6647411614caf34ce2893725f553eb/tests/ps_tests/hanxin.ps.test
    let cases = [
        ("11100001001000101000101100110011111100011111101000000111101101110010000001001110111111111011111111", "ABC\x1d12345678"),
        ("1110000100010001111011011100100011000101011111101000000111101101110010000001001110111111111011111111", "123456789\x1d12345678"),
        (concat!("11100001", "0010", "001010", "001011", "111111", "0001", "1111101000", "1111101000", "1111111111", "0010", "001100", "001101", "111111", "11111111"), "AB\x1d\x1dCD"),
        ("1110000111111111", ""),
    ];
    let mut out = Payload::new();
    let mut parser = Parser::new();
    let mut text = String::new();
    for (bits, expected) in cases {
        assert_eq!(parser.parse(&mut out, &mut text, &data(bits), f64::INFINITY), Some(true));
        assert_eq!(out.bytes(), expected.as_bytes());
        assert!(out.gs1());
        assert!(out.eci().is_empty());
        assert_eq!(text, expected);
    }
}

#[test]
fn exact_mode_transitions_and_independent_text() {
    let mut out = Payload::new();
    let mut parser = Parser::new();
    let mut text = String::new();
    // Region 1 B0A1 to Region 2 D8A1, a GB18030 two-byte and a four-byte
    // glyph: independently fixed BWIPP `hanxin.ps.test` glyph values.
    let bits = concat!("0100", "000000000000", "111111111110", "000000000000", "111111111111",
        "0110", "001010011011001", "111111111111111", "0111", "000000011000010011000");
    assert_eq!(parser.parse(&mut out, &mut text, &data(bits), f64::INFINITY), Some(true));
    assert_eq!(out.bytes(), &[0xb0,0xa1,0xd8,0xa1,0x9d,0x51,0x81,0x39,0xef,0x30]);
    assert_eq!(text.chars().count(), 4);
    let ascii_shift = concat!("0010", "111110", "011100", "111101", "111110", "001010", "111111");
    assert_eq!(parser.parse(&mut out, &mut text, &data(ascii_shift), f64::INFINITY), Some(true));
    assert_eq!(text.as_bytes(), b" \x7fA");
    let opaque = concat!("0011", "0000000000011", "00000000", "11111111", "00011101");
    assert_eq!(parser.parse(&mut out, &mut text, &data(opaque), f64::INFINITY), Some(false));
    assert_eq!(out.bytes(), b"\x00\xff\x1d");
    assert!(!out.gs1());
    assert!(text.is_empty());
}

#[test]
fn eci_widths_offsets_and_byte_only_invalid_projection() {
    let mut out = Payload::new();
    let mut parser = Parser::new();
    let mut text = String::new();
    let bits = concat!("0010", "001010", "111111", "1000", "1000000010000000", "1000", "00011010",
        "0011", "0000000000010", "11000011", "10101001", "1000", "110011110100001000111111");
    assert_eq!(parser.parse(&mut out, &mut text, &data(bits), f64::INFINITY), Some(true));
    assert_eq!(out.bytes(), "Aé".as_bytes());
    assert_eq!(out.eci().iter().map(|e| (e.offset, e.assignment)).collect::<Vec<_>>(),
        [(1,128), (1,26), (3,999999)]);
    assert_eq!(text, "Aé");
    let invalid_utf8 = concat!("1000", "00011010", "0011", "0000000000001", "11000011");
    assert_eq!(parser.parse(&mut out, &mut text, &data(invalid_utf8), f64::INFINITY), Some(false));
    assert_eq!(out.bytes(), &[0xc3]);
    assert!(text.is_empty());
}

#[test]
fn syntax_rejection_and_full_capacity_reuse() {
    let mut out = Payload::new();
    let mut parser = Parser::new();
    let mut text = String::new();
    for bits in ["1111", "00100010101111111111", "111000010010001010111111", "1110000110000001101011111111",
        "000111111010001111111111", "00110000000000010", "10001000000000000110", "0100111111111111"] {
        assert_eq!(parser.parse(&mut out, &mut text, &data(bits), f64::INFINITY), None, "{bits}");
    }
    // Cover every non-profile nibble at a real ordinary mode boundary,
    // regardless of the identity of a particular unsupported extension.
    for mode in 9..=15 {
        let tag = format!("{mode:04b}0000");
        for prefix in ["", "0010001010111111"] {  // A in Text 1, then terminate.
            let bytes = data(&format!("{prefix}{tag}"));
            assert_eq!(parser.parse(&mut out, &mut text, &bytes, f64::INFINITY), None);
        }
    }
    let numeric = format!("0001{}1111111111", "0000000000".repeat(MAX_BYTES / 3));
    let numbers = data(&numeric);
    assert_eq!(parser.parse(&mut out, &mut text, &numbers, f64::INFINITY), Some(true));
    assert_eq!(out.bytes().len(), MAX_BYTES);
    assert!(out.bytes().iter().all(|&b| b == b'0'));
    let controls = data(&"100000011010".repeat(MAX_ECI));
    assert_eq!(parser.parse(&mut out, &mut text, &controls, f64::INFINITY), Some(true));
    assert!(out.bytes().is_empty());
    assert_eq!(out.eci().len(), MAX_ECI);
    assert!(out.eci().iter().all(|e| e.offset == 0 && e.assignment == 26));
    assert!(text.is_empty());
    assert_eq!(parser.parse(&mut out, &mut text, &numbers, f64::NEG_INFINITY), None);
}
