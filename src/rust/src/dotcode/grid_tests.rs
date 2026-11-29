// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

use super::{GridDecoder, Layout, UNKNOWN};

// Published example rows and correction witnesses from the pinned writer test
// vectors retained in _dotcode_vectors.py (see NOTICE-DotCode). For each row,
// these literals pack only the eligible modules, leftmost first. Last-nibble
// padding bits are never sampled. This sampler does not use the production fold.
const FIG7: [[&str; 4]; 2] = [
    [
        "fc 2c 36 c0 3c b8 92 dc aa 00",
        "d6 14 22 e8 b0 fc b6 bc 0a 48",
        "dc 40 ae 98 34 a4 ba e8 ae 50",
        "d4 4c 90 d4 bc e4 a0 98 9a fc",
    ],
    [
        "fe 2c 36 c0 3c b8 92 dc aa 84",
        "d6 14 22 e8 b0 fc b6 bc 8a cc",
        "de 40 ae 98 34 a4 ba e8 ae d4",
        "d6 4c 90 d4 bc e4 a0 98 9a fc",
    ],
];
const FIG8: &str = "fab72 3ad29 d25d6 78d4d eb2c7 6d475 aab5a";
const GS1_FIG5: &str = "9d7a320 b794a78 35b5708 94fd2c8 a75cb48 58bab58 a795b38";
const ONE_ERROR: &str = "fc 40 8e 98 34 a4 ba e8 ae 50";
const OUTSIDE_RADIUS: &str = "fc 40 8e b8 34 94 ba c8 ae 60";
const TWO_BLOCKS: &str = "
    98a7e51e4bae e336ea478f5c 753c739596ac 17327d9354da 65cb94e6e57a 9daca75acb5c
    c59ce4d973c8 7322e6b96a7a db13cb8d74d6 56b1e993d352 9ba55b4af32e cb46fa45de62
    23b8b71b5b4a 127c7aabaa6e 7358767951f6 ae9ae952ed3a 95f8a679e2ac 279c72d5754c
    9729791bc5f4 ad532da9dd36 c68bd1f9c6aa 9cd74e933a3a 936b2e759a2e f5e3ccb54aec
    a6373b273a30 4b72a7566d3a 0ad27c7aabaa f45ee3c939de ae9d72db3688 3ce396abaa68
    b94bc8de2fa2 99b16d4ee9b8 1ab4eab29ad6 e699e6476e3e 9b5973acd178 5e3ccb54aed2
    53c764e7463c
";

fn decode(
    decoder: &mut GridDecoder,
    bank: &str,
    columns: usize,
    mut change: impl FnMut(usize, usize) -> Option<u8>,
) -> Option<()> {
    let rows: Vec<_> = bank.split_ascii_whitespace().collect();
    let eligible = rows.len() * columns / 2;
    let mut sampled = 0;
    let result = decoder.decode(rows.len(), columns, |r, c| {
        assert_eq!((r + c) % 2, 0);
        sampled += 1;
        change(r, c).unwrap_or_else(|| {
            let i = c / 2;
            let nibble = (rows[r].as_bytes()[i / 4] as char).to_digit(16).unwrap();
            ((nibble >> (3 - i % 4)) & 1) as u8
        })
    }, f64::INFINITY);
    if result.is_some() {
        assert_eq!(sampled, eligible);
        assert_eq!(usize::from(decoder.result.rows), rows.len());
        assert_eq!(usize::from(decoder.result.columns), columns);
    }
    result
}

fn assert_payload(decoder: &GridDecoder, bytes: &[u8], gs1: bool, mask: u8, corrections: u16) {
    assert_eq!(decoder.result.payload.bytes(), bytes);
    assert_eq!(decoder.result.payload.gs1, gs1);
    assert_eq!(decoder.result.mask, mask);
    assert_eq!(decoder.result.corrected_codewords, corrections);
}

#[test]
fn both_folds_all_masks_and_sparse_unprimed_edge() {
    let mut decoder = GridDecoder::new();
    for bank in FIG7 {
        for (mask, rows) in bank.into_iter().enumerate() {
            decode(&mut decoder, rows, 13, |_, _| None).unwrap();
            assert_payload(&decoder, b"2741", false, mask as u8, 0);
        }
    }
    decode(&mut decoder, FIG8, 40, |_, _| None).unwrap();
    assert_payload(&decoder, b"0100012345678905", true, 1, 0);
    decode(&mut decoder, GS1_FIG5, 50, |_, _| None).unwrap();
    assert_payload(&decoder, b"1707062010ABC123456", true, 1, 0);
    // Independent writer width 28/forced mask 4 and width 6/forced mask 6.
    // The latter's second mask bit spills into the next row of the fold.
    decode(&mut decoder, "90dc 4fec 96d0 d96c 9784", 28, |_, _| None).unwrap();
    assert_payload(&decoder, b"4242", false, 0, 0);
    decode(&mut decoder, "e e c 8 a c 6 4 c 8 4 a 2 a e 2 c 2 e", 6, |_, _| None).unwrap();
    assert_payload(&decoder, b"Q", false, 2, 0);
}

#[test]
fn priming_does_not_discard_non_corner_evidence() {
    let mut decoder = GridDecoder::new();
    let primed = FIG7[1][2];
    // The last check word's three leading bits are not reserved corners. This
    // observed false dot means only the regular correction may be accepted.
    decode(&mut decoder, primed, 13, |r, c| ((r, c) == (4, 12)).then_some(1)).unwrap();
    assert_payload(&decoder, b"2741", false, 2, 1);
    // An unknown non-corner bit still required recovery, unlike a corner lost
    // to the design itself. Unknown on a forced site does not refute priming.
    decode(&mut decoder, primed, 13, |r, c| ((r, c) == (4, 12)).then_some(UNKNOWN)).unwrap();
    assert_payload(&decoder, b"2741", false, 2, 1);
    decode(&mut decoder, primed, 13, |r, c| ((r, c) == (0, 0)).then_some(UNKNOWN)).unwrap();
    assert_payload(&decoder, b"2741", false, 2, 0);
}

#[test]
fn independently_checks_fill_and_corrects_the_mask_word() {
    let mut decoder = GridDecoder::new();
    // Fig. 8's last folded site is reserved and carries fill, not parity.
    let fill = (6, 0);
    assert!(decode(&mut decoder, FIG8, 40, |r, c| ((r, c) == fill).then_some(0)).is_none());
    decode(&mut decoder, FIG8, 40, |r, c| ((r, c) == fill).then_some(UNKNOWN)).unwrap();
    assert_payload(&decoder, b"0100012345678905", true, 1, 0);
    for bit in [0, UNKNOWN] {
        decode(&mut decoder, FIG7[0][2], 13, |r, c| ((r, c) == (2, 0)).then_some(bit)).unwrap();
        assert_payload(&decoder, b"2741", false, 2, 1);
    }
}

#[test]
fn corrects_legal_substitutions_and_rejects_certified_negative() {
    let mut decoder = GridDecoder::new();
    decode(&mut decoder, ONE_ERROR, 13, |_, _| None).unwrap();
    assert_payload(&decoder, b"2741", false, 2, 1);
    assert!(decode(&mut decoder, OUTSIDE_RADIUS, 13, |_, _| None).is_none());
    assert_eq!(decoder.result.rows, 0);
    assert!(decoder.result.payload.bytes().is_empty());
    decode(&mut decoder, TWO_BLOCKS, 94, |_, _| None).unwrap();
    let expected = [b"abcdefghijklmnopqrstuvwxyz".repeat(4), b"ABCDEFGHIJKLMNOPQRS".to_vec()].concat();
    assert_payload(&decoder, &expected, false, 2, 2);
}

#[test]
fn equal_bytes_with_different_grammar_are_not_equivalent() {
    // Independent writer 2.15.0, width 13/mask 0: GS1 [20]01 versus ordinary 2001.
    let mut gs1 = GridDecoder::new();
    let mut ordinary = GridDecoder::new();
    decode(&mut gs1, "82 5c 2c a0 62 74 f4 bc 1a e8", 13, |_, _| None).unwrap();
    decode(&mut ordinary, "5a 18 3c fc 26 84 8e f0 e8 14", 13, |_, _| None).unwrap();
    assert_payload(&gs1, b"2001", true, 0, 0);
    assert_payload(&ordinary, b"2001", false, 0, 0);
    assert!(!gs1.result.same_message(&ordinary.result));
}

#[test]
fn rejects_invalid_banks_or_expiry_before_sampling_and_clears_result() {
    let mut decoder = GridDecoder::new();
    decode(&mut decoder, FIG7[0][0], 13, |_, _| None).unwrap();
    for (rows, columns, deadline) in [
        (0, 13, f64::INFINITY), (10, 12, f64::INFINITY), (5, 6, f64::INFINITY),
        (201, 200, f64::INFINITY), (usize::MAX, 13, f64::INFINITY), (10, 13, f64::NAN),
        (10, 13, -1.0),
    ] {
        assert!(decoder.decode(rows, columns, |_, _| panic!("invalid or expired"), deadline).is_none());
        assert!(decoder.result.payload.bytes().is_empty());
        assert_eq!(decoder.result.corrected_codewords, 0);
    }
    decode(&mut decoder, FIG7[0][2], 13, |_, _| None).unwrap();
    assert_payload(&decoder, b"2741", false, 2, 0);
}

// The authenticated writer's width-200 mask-0 symbol for b"00" repeated 1470
// times. Pack its 100 eligible sites per row as literals, collapsing identical
// rows into their nine-row periodic bank. Overrides retain the actual writer
// rows; this does not synthesize parity, symbol patterns, or corner placements.
const MAX_PERIOD: [u128; 9] = [
    0xad56ab55aad56ab55aad56ab5,
    0x56ab55aad56ab55aad56ab55a,
    0xab55aad56ab55aad56ab55aad,
    0x55aad56ab55aad56ab55aad56,
    0xaad56ab55aad56ab55aad56ab,
    0xd56ab55aad56ab55aad56ab55,
    0x6ab55aad56ab55aad56ab55aa,
    0xb55aad56ab55aad56ab55aad5,
    0x5aad56ab55aad56ab55aad56a,
];
const MAX_EXCEPTIONS: &[(usize, u128)] = &[
    (0, 0xab59aad56ab55aad56ab55fff),
    (1, 0x56ab55aad56ab55aad56ab55b),
    (2, 0xab55aae3aab55aad56ab55aad),
    (4, 0xaad56ab55aaa7aab55aad56ab),
    (6, 0x6ab55aad56ab55aa97aab55aa),
    (8, 0x5aad56ab55aad56ab55aaeaaa),
    (9, 0xabc6ab55aad56ab55aad56ab5),
    (11, 0xab55aae72ab55aad56ab55aad),
    (13, 0xaad56ab55aad96ab55aad56ab),
    (15, 0x6ab55aad56ab55aaf26ab55aa),
    (17, 0x5aad56ab55aad56ab55aaf52a),
    (18, 0xada6ab55aad56ab55aad56ab5),
    (20, 0xab55aab56ab55aad56ab55aad),
    (22, 0xaad56ab55aaadaab55aad56ab),
    (24, 0x6ab55aad56ab55aae8eab55aa),
    (26, 0x5aad56ab55aad56ab55aa99ea),
    (27, 0xad66ab55aad56ab55aad56ab5),
    (29, 0xab55aad5aab55aad56ab55aad),
    (31, 0xaad56ab55aaaeaab55aad56ab),
    (33, 0x6ab55aad56ab55aab3aab55aa),
    (35, 0x5aad56ab55aad56ab55aad72a),
    (36, 0xaf46ab55aad56ab55aad56ab5),
    (38, 0xab55aad96ab55aad56ab55aad),
    (40, 0xaad56ab55aadc6ab55aad56ab),
    (42, 0x6ab55aad56ab55aae5aab55aa),
    (44, 0x5aad56ab55aad56ab55aac6ea),
    (45, 0xa95eab55aad56ab55aad56ab5),
    (47, 0xab55aa976ab55aad56ab55aad),
    (49, 0xaad56ab55aac6eab55aad56ab),
    (51, 0x6ab55aad56ab55aacceab55aa),
    (53, 0x5aad56ab55aad56ab55aade2a),
    (54, 0xab4eab55aad56ab55aad56ab5),
    (56, 0xab55aadaaab55aad56ab55aad),
    (58, 0xaad56ab55aae66ab55aad56ab),
    (60, 0x6ab55aad56ab55aaec6ab55aa),
    (62, 0x5aad56ab55aad56ab55aae36a),
    (63, 0xabcaab55aad56ab55aad56ab5),
    (65, 0xab55aad96ab55aad56ab55aad),
    (197, 0xb55aad56ab55aad56ab55aad5),
    (198, 0x978aad56ab55aad56ab55aad5),
];

#[test]
fn maximum_size_uses_twenty_shortened_blocks() {
    let mut decoder = GridDecoder::new();
    let mut bank = std::array::from_fn::<_, 199, _>(|row| MAX_PERIOD[row % 9]);
    for &(row, pattern) in MAX_EXCEPTIONS {
        bank[row] = pattern;
    }
    let layout = Layout::new(199, 200).unwrap();
    assert_eq!((layout.systematic, layout.total, layout.stride, layout.fill), (1472, 2210, 20, 17));
    let expected = [b'0'; 2940];
    for correct in [false, true] {
        decoder.decode(199, 200, |r, c| {
            assert_eq!((r + c) % 2, 0);
            // One bit from the mask and one from each of the first two data
            // words: three distinct interleaves, including two zero erasures.
            if correct && r == 198 && matches!(c, 2 | 6 | 24) {
                UNKNOWN
            } else {
                (bank[r] >> (99 - c / 2)) as u8 & 1
            }
        }, f64::INFINITY).unwrap();
        assert_payload(&decoder, &expected, false, 0, if correct { 3 } else { 0 });
    }
}
