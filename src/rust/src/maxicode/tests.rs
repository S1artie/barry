// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

#[path = "grid_vectors.rs"]
mod vectors;

use super::*;

fn bit(rows: &[u32; ROWS], r: usize, c: usize) -> u8 {
    ((rows[r] >> c) & 1) as u8
}

fn corresponding(i: usize) -> (usize, usize) {
    let (row, column) = placement::CELLS[i];
    (usize::from(row), usize::from(column))
}

fn changed(rows: &mut [u32; ROWS], word: usize, bits: u8) {
    for j in 0..6 {
        if bits & (1 << j) != 0 {
            let (row, col) = corresponding(word * 6 + j);
            rows[row] ^= 1 << col;
        }
    }
}

#[test]
fn maxicode_writer_grids_preserve_exact_modes_carrier_and_controls() {
    let mut decoder = GridDecoder::new();
    let mut text = String::with_capacity(2 * MAX_BYTES);
    for (name, mode, bytes, postal, country, service, controls, append, expected_text) in [
        ("carrier-numeric", 2, &b"A\x1dB"[..], "001234567", "840", "007", &[][..], (-1, 0), Some("A\x1dB")),
        ("carrier-short-postal", 2, b"SHORT", "004", "840", "007", &[], (-1, 0), Some("SHORT")),
        ("carrier-alphanumeric", 3, b"PARCEL", "AB12  ", "124", "001", &[], (-1, 0), Some("PARCEL")),
        ("carrier-header", 2, b"[)>\x1e01\x1d96TRACK\x1dADDRESS\x1e\x04", "001234567", "840", "007", &[], (-1, 0), Some("[)>\x1e01\x1d96TRACK\x1dADDRESS\x1e\x04")),
        ("carrier-header-eci", 3, b"[)>\x1e01\x1d96\xc3\xa9", "C5A17B", "826", "009", &[(9, 26)], (-1, 0), Some("[)>\x1e01\x1d96é")),
        ("binary-controls", 4, b"A\x1d\x1e\x04\0\xff\x80\xb6\xf1Z", "", "", "", &[], (-1, 0), Some("A\x1d\x1e\x04\0ÿ\u{80}¶ñZ")),
        ("multiple-eci", 4, b"\xff\xc3\xa9\0\xe9", "", "", "", &[(0, 3), (1, 26), (3, 3)], (-1, 0), Some("ÿé\0é")),
        ("opaque-eci", 4, b"\xff\0", "", "", "", &[(0, 900_001)], (-1, 0), None),
        ("invalid-utf8", 4, b"\xff\0", "", "", "", &[(0, 26)], (-1, 0), None),
        ("enhanced-ecc", 5, b"BARCODE123456789012345678ENHANCED", "", "", "", &[], (-1, 0), Some("BARCODE123456789012345678ENHANCED")),
        ("programming-data", 6, b"\0\xffPROGRAM", "", "", "", &[], (-1, 0), Some("\0ÿPROGRAM")),
        ("append-first", 4, b"FIRST", "", "", "", &[], (0, 2), Some("FIRST")),
        ("append-second", 4, b"SECOND", "", "", "", &[], (1, 2), Some("SECOND")),
    ] {
        let rows = vectors::grid(name);
        let mut rotated = [[0; ROWS]; COLUMNS];
        for row in 0..ROWS {
            for col in 0..COLUMNS {
                rotated[col][ROWS - 1 - row] = bit(&rows, row, col);
            }
        }
        assert_ne!(rows[0], rows[ROWS - 1], "control must be nonsymmetric: {name}");
        decoder.decode(|r, c| rotated[c][ROWS - 1 - r], f64::INFINITY).unwrap_or_else(|| panic!("{name}"));
        let result = &decoder.result;
        assert_eq!(result.mode, mode, "{name}");
        assert_eq!(result.payload.bytes(), bytes, "{name}");
        assert_eq!((result.primary_corrected, result.secondary_corrected), (0, 0), "{name}");
        assert_eq!((result.payload.sequence_index, result.payload.sequence_count), append, "{name}");
        assert!(result.payload.eci().iter().map(|e| (e.offset, e.assignment)).eq(controls.iter().copied()), "{name}");
        let has_text = result.payload.write_text(&mut text, f64::INFINITY).unwrap();
        assert_eq!(has_text.then_some(text.as_str()), expected_text, "{name}");
        if let Some(carrier) = result.carrier {
            assert_eq!(&carrier.postal[..carrier.postal_len], postal.as_bytes(), "{name}");
            assert_eq!(&carrier.country, country.as_bytes(), "{name}");
            assert_eq!(&carrier.service, service.as_bytes(), "{name}");
        } else {
            assert!(postal.is_empty(), "{name}");
        }
    }
}

#[test]
fn maxicode_separate_block_capacity_and_erasure_accounting() {
    let mut decoder = GridDecoder::new();
    let clean = vectors::grid("carrier-numeric");
    let mut rows = clean;
    // Erasure-marked words retain the unaffected bits. Two erasures (one
    // unchanged) plus four errors use all ten primary parity symbols.
    let mut unknown = [[false; COLUMNS]; ROWS];
    let mut erase = |word| {
        let (r, c) = corresponding(word * 6);
        unknown[r][c] = true;
    };
    erase(0);
    erase(1);
    for word in 2..6 { changed(&mut rows, word, 7); }
    // Even secondary: ten errors. Odd secondary: nine errors, two erasures.
    for i in 0..10 { changed(&mut rows, PRIMARY + 2 * i, 37); }
    for i in 0..9 { changed(&mut rows, PRIMARY + 2 * i + 1, 19); }
    erase(PRIMARY + 2 * 9 + 1);
    erase(PRIMARY + 2 * 10 + 1);
    let expected = |range: &[usize]| range.iter().filter(|&&w| {
        let (r, c) = corresponding(w * 6);
        bit(&clean, r, c) != 0
    }).count() as u8;
    decoder.decode(|r, c| if unknown[r][c] { UNKNOWN } else { bit(&rows, r, c) }, f64::INFINITY).unwrap();
    assert_eq!(decoder.result.payload.bytes(), b"A\x1dB");
    assert_eq!(decoder.result.primary_corrected, 4 + expected(&[0, 1]));
    assert_eq!(decoder.result.secondary_corrected, 19 + expected(&[PRIMARY + 19, PRIMARY + 21]));
    changed(&mut rows, PRIMARY + 2 * 10, 37);
    assert!(decoder.decode(|r, c| if unknown[r][c] { UNKNOWN } else { bit(&rows, r, c) }, f64::INFINITY).is_none());
    assert_eq!(decoder.result.mode, 0);
    assert!(decoder.result.payload.bytes().is_empty());
    assert!(decoder.decode(|r, c| bit(&clean, r, c), f64::NEG_INFINITY).is_none());
    decoder.decode(|r, c| bit(&clean, r, c), f64::INFINITY).unwrap();
    assert_eq!(decoder.result.secondary_corrected, 0);
}

#[test]
fn maxicode_named_damage_changes_only_one_secondary_word() {
    // Literal physical cell 122 in Figure 5 is recorded with the generated
    // fixture. Against the same independent grids, flip the named position
    // without deriving it via the reader's inverted extraction bank.
    let mut rows = vectors::grid("named-barry42");
    rows[0] ^= 1;
    let mut decoder = GridDecoder::new();
    decoder.decode(|r, c| bit(&rows, r, c), f64::INFINITY).unwrap();
    assert_eq!(decoder.result.payload.bytes(), b"BARRY42");
    assert_eq!((decoder.result.primary_corrected, decoder.result.secondary_corrected), (0, 1));
}
