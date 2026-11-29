// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

use super::*;

// Matrix modules (one MSB-first integer per row) from the authenticated native
// zint-bindings 1.2.2 (Zint 2.15.0 pin 4896136bdbebb1a0908a5cc419513efa5bf4bf70,
// darwin extension SHA-256 e17b5cea1ac954db28779fe9e530ebe1deb9720610b95ce7ee302001152663f4).
// HANXIN=116, DATA_MODE, option_1=1, option_2=1, option_3=0x400, input 00ff84.
// Row-major logical 0/1 byte digest: 7be682fa1b11f62ff0e153b82003bb99b95c1879e9c29af2cf5794abd344e193.
const ZINT_V1: [u128; 23] = [
    0x7f567f, 0x400e01, 0x5f007d, 0x507105, 0x577575, 0x574f75, 0x577b75,
    0x000e00, 0x0a8f40, 0x0ac1cb, 0x5d3e3b, 0x62de38, 0x22ddc7, 0x50da83,
    0x0164a8, 0x002000, 0x7f4975, 0x017b75, 0x7d5975, 0x057305, 0x75347d,
    0x753401, 0x75357f,
];

// Same writer, option_1=4, option_2=28, option_3=0x300. Input: 248 raw bytes,
// b[i] = 0x80 | (53*i % 128). Occupies all 251 data words, across all 14 blocks
// in three groups. Row-major SHA-256: 2a74806e57eed3606f671f59d6e8b788ae125cc7dc33fe9eb38a6b23bef724fa.
const ZINT_V28: [u128; 77] = [
    0x1fc792ffffe3f2282d7f, 0x100c6000006f89c02c01, 0x17c9d04ae8722721bf7d,
    0x1417c9fedb79d7eb5605, 0x15dd95203f5047eab275, 0x15c1d6c53e60e9804d75,
    0x15d5e5ebff5655a27375, 0x001877b96466bb473b00, 0x0611a9b65f442aae2f40,
    0x16e59781d464c34c7f1e, 0x17dc5f2ee07cf7f1aeb9, 0x1cf69869435c1dbbc8fc,
    0x151b8327725c3b5f8f56, 0x1812f8afe971c1bbeddb, 0x1d38ec2d70465993c929,
    0x1e446ade3b58ae8cd993, 0x1243add7af5dcb48a587, 0x1b0a58ceb544fbd592c6,
    0x1ff3589ebe6d1bb38a4c, 0x1fffffc03f7ffffc3ac1, 0x000003f9f000000d5254,
    0x145d53d3df85ca2d8d3d, 0x1a458b5092c5848b7b3f, 0x1a3a1a602a92842a4bb6,
    0x0bc733d2b2b1a3ec726f, 0x1afb926568b1a7cd1e56, 0x1206eb9b34f88be80d4e,
    0x0970eaefc0b66d885d27, 0x06b2735d13328969faad, 0x0c943a728c261ceceb04,
    0x0ebf42695df0a5caebc7, 0x037c3aeef0b74b6c8c6f, 0x1d67d3962777f4aa1177,
    0x09d3c33a8babd0e94783, 0x0bebeb02a0b6efc9cd42, 0x1c0573bc4bd24c0d7e32,
    0x0061f3c5e4fed68c78db, 0x01e2ba4a7cfd30ea8f63, 0x141103fffff72f2fffff,
    0x05014800006898a00001, 0x158ace40f162568a7f31, 0x143ba3760d6ef5eb08a1,
    0x1c9b0787504650a5c1b5, 0x1b3d3473625ab700663d, 0x1f1ebac8864b5c1ce559,
    0x105b5112987b76cbef11, 0x1669f608cc74f073bedd, 0x1d9788c6684be5da720d,
    0x18f66710d14835b62545, 0x1271994ce9547167522d, 0x1c123abcdd68b47644a9,
    0x10d36eb4715b4b5ac621, 0x14813017f27d9553d395, 0x1c8224a4d87802f1ffed,
    0x15c12ced596040912b31, 0x14fc8e25375ef069b72d, 0x120bf60b8576aa03cdb4,
    0x1ffffee3547ffffc0d41, 0x000002cef90000095094, 0x0aa6e3d51413004b434f,
    0x1a81fb37536dfbaff3d4, 0x152a1279ab7b6b8946f5, 0x0d7fab79d5026c69dd90,
    0x0db0b201d3f0790d5f88, 0x1c8952f5cc16dc2a7730, 0x18902a2d74717dca3092,
    0x0e0ce28208c490afbcb9, 0x1b18db02fd27392ee8f7, 0x005eaa5d98d47c6d6f0c,
    0x00193b15bfb575ebf300, 0x1fd93a736673262b3d75, 0x0052ea67bce10728e275,
    0x1f414af342593b082175, 0x014d3a5b04c8f12cbd05, 0x1d528a570f95c28de67d,
    0x1d405287530c30ed6201, 0x1d5e7bffff54748ffe7f,
];

// Published BWIPP writer fixtures for (12345), masks 1 and 2 (wire indices 0 and 1).
// https://github.com/bwipp/postscriptbarcode/blob/3f2f6f316c6647411614caf34ce2893725f553eb/tests/ps_tests/hanxin.ps.test#L2092-L2148
// The author's output includes the alternating unprotected structural tail.
const BWIPP_M0: [u128; 23] = [
    0x7f447f, 0x404901, 0x5f007d, 0x501c05, 0x577075, 0x570175, 0x570275,
    0x005a00, 0x0a80d5, 0x0ff008, 0x027003, 0x180324, 0x000200, 0x430025,
    0x5580a8, 0x000700, 0x7f2275, 0x016075, 0x7d0375, 0x051c05, 0x75207d,
    0x754101, 0x75017f,
];
const BWIPP_M1: [u128; 23] = [
    0x7f117f, 0x402301, 0x5f147d, 0x507705, 0x572475, 0x576b75, 0x571675,
    0x007000, 0x0a9515, 0x255aa2, 0x572556, 0x32a98e, 0x555755, 0x69aa8f,
    0x5454a8, 0x002d00, 0x7f3675, 0x014b75, 0x7d1675, 0x057705, 0x75347d,
    0x756a01, 0x75547f,
];

const NO_DEADLINE: f64 = f64::INFINITY;

fn at<const N: usize>(rows: &[u128; N], row: usize, col: usize) -> u8 {
    ((rows[row] >> (N - 1 - col)) & 1) as u8
}

#[test]
fn extracts_writer_codewords_for_all_masks_and_both_tails() {
    let mut grid = GridDecoder::new();
    for (m, rows) in [&BWIPP_M0, &BWIPP_M1].into_iter().enumerate() {
        let symbol = grid.metadata(23, |r, c| at(rows, r, c), NO_DEADLINE).unwrap();
        assert_eq!(symbol, Symbol { version: 1, level: 2, mask: m as u8 });
        let (words, changed) = grid.decode(23, symbol, |r, c| at(rows, r, c), NO_DEADLINE).unwrap();
        // Independent expected bytes: the pinned BWIPP (12345) debugbits literal
        // 0001 | 0001111011 | 0000101101 | 1111111110, then padding.
        assert_eq!(words, &[0x11, 0xec, 0x2d, 0xff, 0x80, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]);
        assert_eq!(changed, 0);
    }

    let sample = |r, c| at(&ZINT_V28, r, c);
    let symbol = grid.metadata(77, sample, NO_DEADLINE).unwrap();
    assert_eq!(symbol, Symbol { version: 28, level: 4, mask: 2 });
    let (words, changed) = grid.decode(77, symbol, sample, NO_DEADLINE).unwrap();
    // Zint hx_calculate_binary (hanxin.c L647–L663): 0011 then the 13-bit
    // count 248, then all raw bytes, here each crossing a codeword boundary.
    let mut expected = [0; 251];
    expected[0] = 0x30;
    expected[1] = 0x7c;
    for i in 0..248 {
        let byte = 0x80 | ((53 * i % 128) as u8);
        expected[2 + i] |= byte >> 1;
        expected[3 + i] = byte << 7;
    }
    assert_eq!(words, &expected);
    assert_eq!(changed, 0);

    let sample = |r, c| at(&ZINT_V1, r, c);
    let symbol = grid.metadata(23, sample, NO_DEADLINE).unwrap();
    assert_eq!(symbol, Symbol { version: 1, level: 1, mask: 3 });
    let (words, changed) = grid.decode(23, symbol, sample, NO_DEADLINE).unwrap();
    assert_eq!(words, &ZINT_V1_DATA);
    assert_eq!(changed, 0);
}

// Zint debug datastream for input 00ff84 (21 data words).
const ZINT_V1_DATA: [u8; 21] = [
    0x30, 0x01, 0x80, 0x7f, 0xc2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
];

#[test]
fn payload_correction_at_the_mixed_bound_counts_changed_words() {
    let mut grid = GridDecoder::new();
    let sample = |r, c| at(&ZINT_V1, r, c);
    let symbol = grid.metadata(23, sample, NO_DEADLINE).unwrap();
    // In v1, the first 9 rows have five payload modules each (cols 9..14).
    // Picket order begins 0,13,1,14,2. Erase a one in word 0 and a zero
    // in word 1; flip the MSB of word 2. 2*1 + 2 = all four check words.
    let sample_mixed = |r, c| match (r, c) {
        (0, 11) | (3, 10) => UNKNOWN,
        (6, 11) => 1 ^ sample(r, c),
        _ => sample(r, c),
    };
    let (words, changed) = grid.decode(23, symbol, sample_mixed, NO_DEADLINE).unwrap();
    assert_eq!(words, &ZINT_V1_DATA);
    assert_eq!(changed, 2);

    // Even when a missing observation was a zero, its erasure still consumes
    // the block budget. These five first bits belong to five different words.
    let too_many = |r, c| match (r, c) {
        (0, 9) | (1, 12) | (3, 10) | (4, 13) | (6, 11) => UNKNOWN,
        _ => sample(r, c),
    };
    assert!(grid.decode(23, symbol, too_many, NO_DEADLINE).is_none());
    let (words, changed) = grid.decode(23, symbol, sample, NO_DEADLINE).unwrap();
    assert_eq!(words, &ZINT_V1_DATA);
    assert_eq!(changed, 0);
}

#[test]
fn structure_recovers_errors_without_accepting_inconsistent_evidence() {
    let mut grid = GridDecoder::new();
    let damaged = |r, c| {
        // First and seventh protected nibbles, damaged in both replicas.
        let bit = at(&ZINT_V1, r, c);
        bit ^ u8::from(matches!((r, c), (8, 0) | (8, 16) | (14, 22) | (14, 6)))
    };
    assert_eq!(grid.metadata(23, damaged, NO_DEADLINE), Some(Symbol { version: 1, level: 1, mask: 3 }));

    let contradictory = |r, c| at(if r < 11 { &BWIPP_M0 } else { &BWIPP_M1 }, r, c);
    assert!(grid.metadata(23, contradictory, NO_DEADLINE).is_none());

    let wrong_size = |r, c| {
        // Move only the observed corner evidence outward to fit a 25×25 grid.
        let original = |i| if i >= 16 { i - 2 } else { i };
        at(&ZINT_V1, original(r), original(c))
    };
    assert!(grid.metadata(25, wrong_size, NO_DEADLINE).is_none());
}

#[test]
fn structure_combines_complementary_erasures_but_rejects_missing_nibbles() {
    let mut grid = GridDecoder::new();
    let positions: [[(usize, usize); STRUCTURE_BITS]; 2] = [
        std::array::from_fn(|i| structure_position(23, i)),
        std::array::from_fn(|i| {
            let (r, c) = structure_position(23, i);
            (22-r, 22-c)
        }),
    ];
    let missing = |r, c| -> u8 {
        for (copy, copy_positions) in positions.iter().enumerate() {
            if let Some(i) = copy_positions.iter().position(|&cell| cell == (r, c)) {
                // Every nibble is individually erased in each copy.
                if i % 4 / 2 == copy {
                    return UNKNOWN;
                }
            }
        }
        at(&ZINT_V1, r, c)
    };
    assert_eq!(grid.metadata(23, missing, NO_DEADLINE), Some(Symbol { version: 1, level: 1, mask: 3 }));

    let too_many = |r, c| {
        if positions.iter().any(|copy| copy.iter().step_by(4).take(5).any(|&cell| cell == (r, c))) {
            UNKNOWN
        } else {
            at(&ZINT_V1, r, c)
        }
    };
    assert!(grid.metadata(23, too_many, NO_DEADLINE).is_none());
}

#[test]
fn reserved_cells_leave_published_capacity_at_every_version() {
    let mut reserved = [false; MAX_SIZE * MAX_SIZE];
    for (index, layout) in LAYOUTS.iter().enumerate() {
        let version = index + 1;
        let size = 21 + 2 * version;
        let cells = &mut reserved[..size * size];
        reserve(size, layout, cells);
        assert_eq!(cells.iter().filter(|&&fixed| !fixed).count(), usize::from(layout.modules), "v{version}");
    }
}
