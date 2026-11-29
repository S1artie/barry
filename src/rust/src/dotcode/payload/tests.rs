// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

use super::*;

const UNLIMITED: f64 = f64::INFINITY;

fn decode(words: &[u16]) -> Payload {
    let mut payload = Payload::new();
    assert_eq!(payload.parse(words, UNLIMITED), Some(()), "{words:?}");
    payload
}

fn assert_text(payload: &Payload, expected: Option<&str>) {
    let mut text = String::with_capacity(MAX_TEXT_BYTES);
    text.push_str("stale");
    assert_eq!(payload.write_text(&mut text, UNLIMITED), Some(expected.is_some()));
    assert_eq!(text, expected.unwrap_or_default());
}

#[test]
fn named_writer_samples() {
    // Sampled data banks from the authenticated Zint writer and the literal
    // recipes in `_dotcode_named.py` (including the emitted terminal pads).
    // Unfolding/unmasking was independent of the production parser and grid.
    let plain = [
        (&[106, 34, 33, 50, 50, 57, 20, 18][..], b"BARRY42".as_slice(), false),
        (&[107, 17, 26, 12, 31, 106, 34, 33, 50, 50, 57], b"17261231BARRY", false),
        (&[10, 106, 33, 34, 35, 107, 18, 103, 11, 23], b"10ABC\x1d21123", true),
        (&[101, 59, 9, 30, 94, 16, 21, 93, 40, 37, 44, 44, 47, 68], b"[)>\x1e05\x1dHELLO\x04", false),
    ];
    for (words, bytes, gs1) in plain {
        let payload = decode(words);
        assert_eq!(payload.bytes(), bytes);
        assert_eq!(payload.gs1, gs1);
        assert_eq!(payload.macro_format, None);
        assert_text(&payload, Some(std::str::from_utf8(bytes).unwrap()));
    }

    let programming = decode(&[109, 106, 35, 47, 46, 38, 41, 39, 20, 18]);
    assert_eq!(programming.bytes(), b"CONFIG42");
    assert!(programming.reader_programming);
    assert!(!programming.gs1);
    let append = decode(&[106, 48, 33, 50, 52, 17, 23, 40, 58, 108]);
    assert_eq!(append.bytes(), b"PART17");
    assert_eq!((append.sequence_index, append.sequence_count), (Some(17), Some(35)));

    for (macro_word, digits, bytes) in [
        (97, *b"05", b"[)>\x1e05\x1dHELLO\x1e\x04"),
        (98, *b"06", b"[)>\x1e06\x1dHELLO\x1e\x04"),
        (99, *b"12", b"[)>\x1e12\x1dHELLO\x1e\x04"),
    ] {
        let payload = decode(&[106, macro_word, 40, 37, 44, 44, 47]);
        assert_eq!(payload.bytes(), bytes);
        assert_eq!(payload.macro_format, Some(digits));
    }
    let general = decode(&[106, 100, 16, 17, 99, 40, 37, 44, 44, 47]);
    assert_eq!(general.bytes(), b"[)>\x1e01\x1dHELLO\x04");
    assert_eq!(general.macro_format, Some(*b"01"));
    assert_eq!(decode(&[102, 97, 42, 106]).bytes(), b"[)>\x1e05\x1d42\x1e\x04");
    assert_eq!(decode(&[103, 100, 16, 16, 33, 15]).bytes(), b"[)>\x1e00A15\x04");
}

#[test]
fn named_eci_samples() {
    let opaque = decode(&[108, 40, 7, 68, 101, 64, 111, 95, 33, 64]);
    assert_eq!(opaque.bytes(), b"\0\xffA\0");
    assert_eq!(opaque.eci(), &[Eci { offset: 0, assignment: 899 }]);
    assert_text(&opaque, None);

    let latin1 = decode(&[108, 3, 104, 35, 65, 70, 112, 2, 27]);
    assert_eq!(latin1.bytes(), b"Caf\xe9");
    assert_eq!(latin1.eci(), &[Eci { offset: 0, assignment: 3 }]);
    assert_text(&latin1, Some("Café"));

    let utf8 = decode(&[108, 26, 104, 35, 65, 70, 112, 75, 97, 47, 31, 36, 96]);
    assert_eq!(utf8.bytes(), "Café雪".as_bytes());
    assert_eq!(utf8.eci(), &[Eci { offset: 0, assignment: 26 }]);
    assert_text(&utf8, Some("Café雪"));

    let ordered = decode(&[108, 103, 64, 80, 112, 98, 101, 23, 17, 30, 0, 4, 79, 101]);
    assert_eq!(ordered.bytes(), b"\xff\0\xfe\xc3\xa9");
    assert_eq!(ordered.eci(), &[Eci { offset: 0, assignment: 811_799 }, Eci { offset: 3, assignment: 26 }]);
    assert_text(&ordered, None);
}

#[test]
fn alphabet_position_and_routes() {
    // Numeric and compressed date leading pairs declare GS1; an initial
    // escape suppresses the declaration and is not a literal GS either.
    let words = [100, 26, 12, 31, 102, 33, 107, 21, 0];
    let numeric = decode(&words);
    assert!(numeric.gs1);
    assert_eq!(numeric.bytes(), b"1726123110A\x1d2100");
    let mut escaped = vec![107];
    escaped.extend_from_slice(&words);
    let escaped = decode(&escaped);
    assert!(!escaped.gs1);
    assert_eq!(escaped.bytes(), numeric.bytes());

    // Zint `test_input` cases 34 and 37, with direct alternate shifts.
    let mixed = decode(&[110, 64, 12, 111, 0, 34, 112, 3, 16, 66, 110, 21, 22]);
    assert_eq!(mixed.bytes(), b"\x8012\xa034\x81\x8256");
    let shift_six = decode(&[101, 65, 101, 65, 66, 67, 97, 96, 100]);
    assert_eq!(shift_six.bytes(), b"\x01abc\t\r\n\x1e");
    let shifted_fnc1 = decode(&[101, 64, 104, 12, 107, 34, 93]);
    assert_eq!(shifted_fnc1.bytes(), b"\x0012\x1d34\x1d");
    let latches = decode(&[101, 64, 102, 65, 101, 73, 106, 8, 9, 106, 96, 98, 99, 100, 106]);
    assert_eq!(latches.bytes(), b"\0a\t0809\r\n\x1c\x1d\x1e");
    assert_text(&latches, Some("\0a\t0809\r\n\x1c\x1d\x1e"));
}

#[test]
fn binary_groups_interrupts_and_eci() {
    // Literal base-103 digits converted forward from 1 through 5 base-259
    // values; includes both natural X finish and explicit finish/padding.
    for (radix, count) in [
        (&[1, 25][..], 1),
        (&[3, 14, 12], 2),
        (&[7, 91, 52, 45], 3),
        (&[19, 86, 10, 89, 44], 4),
        (&[49, 90, 53, 33, 90, 95], 5),
    ] {
        let mut words = vec![112];
        words.extend_from_slice(radix);
        let expected = &b"\x80\x81\x82\x83\x84"[..count];
        assert_eq!(decode(&words).bytes(), expected);
        words.extend_from_slice(&[109, 106, 106]);
        assert_eq!(decode(&words).bytes(), expected);
    }
    let interrupt = decode(&[112, 1, 25, 108, 1, 2, 3, 4, 5, 6, 7, 3, 14, 12, 111, 8]);
    assert_eq!(interrupt.bytes(), b"\x8001020304050607\x80\x8108");

    // The three-byte ECI starts at the last value of the first radix group;
    // the second group finishes it and changes ECI again at the same offset.
    // Its argument bytes are 12, 99, 23 (0x0c6317 = 811799).
    let cross = decode(&[112, 35, 32, 64, 36, 102, 24, 4, 83, 6, 67, 63, 97, 4, 79, 101]);
    assert_eq!(cross.bytes(), b"Z\xff\0\xfe\xc3\xa9");
    assert_eq!(cross.eci(), &[Eci { offset: 4, assignment: 811_799 }, Eci { offset: 4, assignment: 26 }]);
    assert_text(&cross, None);
    let long = decode(&[112, 39, 69, 43, 90, 50]);
    assert_eq!(long.bytes(), b"\xfe");
    assert_eq!(long.eci(), &[Eci { offset: 0, assignment: 899 }]);
}

#[test]
fn append_with_padding_and_latches() {
    // Zint places pads before append and may rewrite the X→A latch to a
    // second pad. A trailing pad after the field is legal as well.
    for (words, bytes, index, count) in [
        (&[101, 65, 66, 67, 68, 106, 18, 19, 108][..], b"\x01\x02\x03\x04".as_slice(), 2, 3),
        (&[107, 12, 34, 56, 78, 90, 101, 25, 33, 108], b"1234567890", 9, 10),
        (&[107, 17, 106, 106, 101, 17, 18, 108], b"17", 1, 2),
        (&[112, 1, 25, 109, 17, 57, 108], b"\x80", 1, 34),
        (&[112, 1, 25, 109, 106, 106, 17, 58, 108], b"\x80", 1, 35),
        (&[106, 33, 58, 58, 108, 106, 106], b"A", 35, 35),
    ] {
        let payload = decode(words);
        assert_eq!(payload.bytes(), bytes);
        assert_eq!((payload.sequence_index, payload.sequence_count), (Some(index), Some(count)));
    }
    let eci_ends_in_fnc2 = decode(&[106, 33, 108, 40, 1, 108]);
    assert_eq!(eci_ends_in_fnc2.bytes(), b"A");
    assert_eq!(eci_ends_in_fnc2.eci(), &[Eci { offset: 1, assignment: 261 }]);
    assert_eq!(eci_ends_in_fnc2.sequence_count, None);
}

#[test]
fn strict_text_preserves_raw_and_eci() {
    let none = decode(&[112, 2, 27]);
    assert_eq!(none.bytes(), b"\xe9");
    assert_text(&none, None);
    let invalid = decode(&[108, 26, 111, 35, 108, 26, 111, 9]);
    assert_eq!(invalid.bytes(), "é".as_bytes());
    assert_text(&invalid, None); // A UTF-8 sequence cannot cross an ECI boundary.
    let duplicates = decode(&[108, 0, 108, 26, 111, 35, 111, 9, 108, 40, 7, 68]);
    assert_eq!(duplicates.bytes(), "é".as_bytes());
    assert_eq!(duplicates.eci(), &[
        Eci { offset: 0, assignment: 0 }, Eci { offset: 0, assignment: 26 },
        Eci { offset: 2, assignment: 899 },
    ]);
    assert_text(&duplicates, Some("é")); // Unknown empty segments do not affect projection.
    let envelope = decode(&[106, 97, 108, 3, 111, 73]);
    assert_eq!(envelope.bytes(), b"[)>\x1e05\x1d\xe9\x1e\x04");
    assert_eq!(envelope.eci(), &[Eci { offset: 7, assignment: 3 }]);
    assert_text(&envelope, Some("[)>\x1e05\x1dé\x1e\x04"));
    assert_text(&decode(&[108, 0, 106]), Some(""));
}

#[test]
fn malformed_controls_do_not_leave_a_live_prefix() {
    let mut payload = Payload::new();
    for bad in [
        &[][..], &[113], &[101], &[101, 64, 102], &[110], &[110, 63], &[111, 96],
        &[103, 33], &[103, 33, 106], &[100, 26, 12], &[100, 26, 100, 31],
        &[106, 100, 16], &[106, 100, 16, 33], &[108], &[108, 40, 0], &[108, 103, 64, 81],
        &[106, 33, 16, 18, 108], &[106, 33, 17, 17, 108], &[106, 33, 19, 18, 108],
        &[12, 109, 34], &[101, 64, 109, 12], &[106, 33, 109, 12], &[112, 1, 25, 112, 12],
        &[112], &[112, 1], &[112, 2, 53], &[112, 102, 102, 102, 102, 102, 102],
        &[112, 2, 50], &[112, 6, 28, 23],
        &[112, 39, 85, 89, 66, 66], // [258, 12, 99, 24] = 811800, one above the limit.
        &[112, 2, 50, 109], &[112, 1, 25, 108, 21, 22], &[112, 1, 25, 111],
    ] {
        assert_eq!(payload.parse(&[109, 12, 108, 3, 101, 17, 18, 108], UNLIMITED), Some(()));
        assert_eq!(payload.parse(bad, UNLIMITED), None, "{bad:?}");
        assert!(payload.bytes().is_empty() && payload.eci().is_empty());
        assert!(!payload.gs1 && !payload.reader_programming);
        assert_eq!(payload.macro_format, None);
        assert_eq!((payload.sequence_index, payload.sequence_count), (None, None));
    }
}

#[test]
fn exact_capacity_witnesses_and_reuse() {
    let mut words = vec![102, 97];
    for _ in 0..367 {
        words.extend_from_slice(&[100, 26, 12, 31]);
    }
    words.push(42);
    assert_eq!(words.len(), MAX_DATA_WORDS);
    let mut payload = decode(&words);
    let mut text = String::with_capacity(MAX_TEXT_BYTES);
    assert_eq!(payload.bytes().len(), 3681);
    assert_eq!(payload.write_text(&mut text, UNLIMITED), Some(true));
    assert_eq!(text.len(), 3681);
    assert!(text.starts_with("[)>\x1e05\x1d1726123110"));
    assert!(text.ends_with("42\x1e\x04"));

    words.truncate(words.len() - 5);
    words.extend_from_slice(&[10, 20, 30, 108, 3]);
    assert_eq!(words.len(), MAX_DATA_WORDS);
    assert_eq!(payload.parse(&words, UNLIMITED), Some(()));
    assert_eq!(payload.eci(), &[Eci { offset: 3673, assignment: 3 }]);

    words.clear();
    for _ in 0..MAX_ECI {
        words.extend_from_slice(&[108, 3]);
    }
    words.push(0);
    assert_eq!(words.len(), MAX_DATA_WORDS);
    assert_eq!(payload.parse(&words, UNLIMITED), Some(()));
    assert_eq!(payload.eci().len(), 735);
    assert!(payload.eci().iter().all(|c| *c == Eci { offset: 0, assignment: 3 }));
    assert_text(&payload, Some("00"));
    let mut retained = Payload::new();
    retained.copy_from(&payload);
    assert!(retained.same_message(&payload));

    words.clear();
    words.extend_from_slice(&[108, 3, 112]);
    for _ in 0..244 {
        words.extend_from_slice(&[99, 37, 60, 65, 99, 99]); // Five Latin-1 0xff bytes.
    }
    words.extend_from_slice(&[15, 73, 64, 1]); // Three more Latin-1 0xff bytes.
    assert_eq!(words.len(), MAX_DATA_WORDS);
    assert_eq!(payload.parse(&words, UNLIMITED), Some(()));
    assert_eq!(payload.bytes().len(), 1223);
    assert_eq!(payload.write_text(&mut text, UNLIMITED), Some(true));
    assert_eq!(text.len(), 2446);
    assert!(text.chars().all(|c| c == 'ÿ'));
    assert!(!retained.same_message(&payload));
    assert_eq!(retained.eci().len(), MAX_ECI);
    assert_text(&retained, Some("00"));

    assert_eq!(payload.write_text(&mut text, f64::NEG_INFINITY), None);
    assert!(text.is_empty());
    assert_eq!(payload.parse(&[12], f64::NEG_INFINITY), None);
    words.push(106);
    assert_eq!(payload.parse(&words, UNLIMITED), None);
    assert_eq!(payload.parse(&[12], UNLIMITED), Some(()));
    assert!(payload.gs1);
    assert_eq!(payload.bytes(), b"12");
}
