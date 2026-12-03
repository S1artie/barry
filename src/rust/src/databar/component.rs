// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT AND BSD-3-Clause
// Copyright (c) 2026 Barry contributors

//! Measured CC-A and CC-B row banks. This layer knows neither the primary
//! message nor where in the source image the rows were measured.
use crate::pdf417::algebra::{expired, CorrectionScratch};
use crate::pdf417::decoder::unpack_byte_codewords;
use crate::pdf417::tables::{lookup, CENTRE_RAP, MICRO_LAYOUTS, SIDE_RAP};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum Mode {
    A,
    B,
}

/// A normative size. RAP indices are zero-based in the shared 52-pattern
/// cycle, and `None` denotes a physically absent RAP, not its first pattern.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) struct Layout {
    pub(super) mode: Mode,
    pub(super) columns: u8,
    pub(super) rows: u8,
    parity: u8,
    pub(super) left_rap: Option<u8>,
    pub(super) centre_rap: Option<u8>,
    pub(super) right_rap: u8,
    pub(super) cluster: u8,
    pub(super) bit_capacity: u16,
}

impl Layout {
    /// Printed width, including the right RAP and single stop module.
    pub(super) const fn width(self) -> usize {
        self.columns as usize * 17
            + 10 * self.left_rap.is_some() as usize
            + 10 * self.centre_rap.is_some() as usize
            + 11
    }

    const fn data_words(self) -> usize {
        self.columns as usize * self.rows as usize - self.parity as usize
    }

    const fn word_offset(self, column: usize) -> usize {
        // The centre RAP precedes word 1 in three columns, word 2 in four.
        let after_centre = self.centre_rap.is_some() && column >= self.columns as usize - 2;
        17 * column + 10 * (self.left_rap.is_some() as usize + after_centre as usize)
    }
}

// ISO/IEC 24723 CC-A sizes/addresses and exact target bit lengths, checked
// against cc_aVariants, cc_aRAPTable and cc_a_calc_padding from Zint 2.15.0
// (4896136bdbebb1a0908a5cc419513efa5bf4bf70, backend/composite.h and
// backend/composite.c; see distributed NOTICE-PDF417). Addresses here are in
// source-table numbering; the unprinted left RAP in width 3 is omitted.
const fn cc_a(columns: u8, rows: u8, parity: u8, bits: u16, rap: [u8; 3], cluster: u8) -> Layout {
    Layout {
        mode: Mode::A,
        columns,
        rows,
        parity,
        left_rap: rap[0].checked_sub(1),
        centre_rap: rap[1].checked_sub(1),
        right_rap: rap[2] - 1,
        cluster,
        bit_capacity: bits,
    }
}

const CC_A: [Layout; 17] = [
    cc_a(2, 5, 4, 59, [39, 0, 19], 2),
    cc_a(2, 6, 4, 78, [1, 0, 33], 0),
    cc_a(2, 7, 5, 88, [32, 0, 12], 1),
    cc_a(2, 8, 5, 108, [8, 0, 40], 1),
    cc_a(2, 9, 6, 118, [14, 0, 46], 1),
    cc_a(2, 10, 6, 138, [43, 0, 23], 0),
    cc_a(2, 12, 7, 167, [20, 0, 52], 1),
    cc_a(3, 4, 4, 78, [0, 43, 23], 1),
    cc_a(3, 5, 5, 98, [0, 33, 13], 0),
    cc_a(3, 6, 6, 118, [0, 37, 17], 1),
    cc_a(3, 7, 7, 138, [0, 47, 27], 2),
    cc_a(3, 8, 7, 167, [0, 1, 33], 2),
    cc_a(4, 3, 4, 78, [40, 20, 52], 0),
    cc_a(4, 4, 5, 108, [43, 23, 3], 0),
    cc_a(4, 5, 6, 138, [46, 26, 6], 0),
    cc_a(4, 6, 7, 167, [34, 14, 46], 0),
    cc_a(4, 7, 8, 197, [29, 9, 41], 1),
];

// cc_b_calc_padding in the same source, in MICRO_LAYOUTS order, beginning
// at the first two-column layout. Word capacity alone cannot distinguish a
// trailing run of five literal bytes from a five-word six-byte group.
const CC_B_BITS: [u16; 28] = [
    56, 104, 160, 208, 256, 296, 336, // two columns
    32, 72, 112, 152, 208, 304, 416, 536, 648, 768, // three columns
    56, 96, 152, 208, 264, 352, 496, 672, 840, 1016, 1184, // four columns
];
const MAX_BYTES: usize = 1184 / 8;
const MAX_WORDS: usize = 4 * 44;
const MAX_PARITY: usize = 50;

/// Only CC-B widths paired with DataBar are included; a MicroPDF417 layout
/// does not on its own imply that the received words belong to a composite.
pub(super) fn layouts(columns: u8) -> impl Iterator<Item = Layout> {
    let a = CC_A.iter().copied().filter(move |layout| layout.columns == columns);
    let b = MICRO_LAYOUTS[MICRO_LAYOUTS.len() - CC_B_BITS.len()..]
        .iter()
        .zip(&CC_B_BITS)
        .filter(move |(micro, _)| micro.columns == u16::from(columns))
        .map(move |(micro, &bit_capacity)| Layout {
            mode: Mode::B,
            columns,
            rows: micro.rows as u8,
            parity: micro.parity as u8,
            left_rap: Some(micro.left_rap),
            centre_rap: (columns >= 3).then_some(micro.centre_rap),
            right_rap: micro.right_rap,
            cluster: micro.cluster,
            bit_capacity,
        });
    a.chain(b)
}

/// Exact row framing is never a correctable symbol word. Require the prescribed
/// RAPs (including rotation and progression) and the actual final stop bar.
pub(super) fn rap_matches(
    layout: Layout,
    row: usize,
    sample: &mut impl FnMut(usize, usize, usize) -> Option<u32>,
) -> bool {
    if row >= usize::from(layout.rows) {
        return false;
    }
    let rap_index = |start: u8| (usize::from(start) + row) % SIDE_RAP.len();
    // A single sample for the right RAP and its stop bar. Check it first: the
    // right RAP is present in every layout, including three-column CC-A.
    let right = u32::from(SIDE_RAP[rap_index(layout.right_rap)]);
    if sample(row, layout.width() - 11, 11) != Some((right << 1) | 1) {
        return false;
    }
    if let Some(left) = layout.left_rap {
        if sample(row, 0, 10) != Some(u32::from(SIDE_RAP[rap_index(left)])) {
            return false;
        }
    }
    if let Some(centre) = layout.centre_rap {
        let offset = layout.word_offset(usize::from(layout.columns) - 2) - 10;
        if sample(row, offset, 10) != Some(u32::from(CENTRE_RAP[rap_index(centre)])) {
            return false;
        }
    }
    true
}

pub(super) struct Binary<'a> {
    #[cfg(test)]
    pub(super) mode: Mode,
    data: [u8; MAX_BYTES],
    bit_len: usize,
    pub(super) escape: Option<&'a [u16]>,
}

impl Binary<'_> {
    /// Packed MSB first, with the exact component bit length (CC-A need not end
    /// at a byte boundary). The parser must not treat tail zeros as data.
    pub(super) fn bits(&self) -> (&[u8], usize) {
        (&self.data[..self.bit_len.div_ceil(8)], self.bit_len)
    }
}

pub(super) struct Decoder {
    correction: CorrectionScratch,
    words: [u16; MAX_WORDS],
    erasures: [u16; MAX_PARITY],
}

impl Decoder {
    pub(super) fn new() -> Self {
        Self {
            correction: CorrectionScratch::new(),
            words: [0; MAX_WORDS],
            erasures: [0; MAX_PARITY],
        }
    }

    /// Sampling returns an exact, MSB-first module sequence, or `None` when a
    /// measurement is unavailable. Unknown cells become erasures, not repaired
    /// widths or words. Row framing is required independently of correction.
    pub(super) fn decode(
        &mut self,
        layout: Layout,
        mut sample: impl FnMut(usize, usize, usize) -> Option<u32>,
        deadline: f64,
    ) -> Option<Binary<'_>> {
        let rows = usize::from(layout.rows);
        let columns = usize::from(layout.columns);
        let parity = usize::from(layout.parity);
        let words = self.words.get_mut(..rows * columns)?;
        let mut erased = 0;
        for (row, row_words) in words.chunks_exact_mut(columns).enumerate() {
            if expired(deadline) || !rap_matches(layout, row, &mut sample) {
                return None;
            }
            let cluster = (usize::from(layout.cluster) + row) % 3;
            for (column, word) in row_words.iter_mut().enumerate() {
                *word = if let Some(value) = sample(row, layout.word_offset(column), 17)
                    .and_then(|bits| lookup(cluster, bits))
                {
                    value
                } else {
                    if erased == parity {
                        return None;
                    }
                    self.erasures[erased] = (row * columns + column) as u16;
                    erased += 1;
                    0
                };
            }
        }
        // GF(929) checks the combined errors/erasures budget and verifies the
        // corrected stream against a fresh syndrome before returning success.
        self.correction.correct(words, &self.erasures[..erased], parity, deadline).ok()?;

        let bit_len = usize::from(layout.bit_capacity);
        let mut binary = Binary {
            #[cfg(test)]
            mode: layout.mode,
            data: [0; MAX_BYTES],
            bit_len,
            escape: None,
        };
        let data = &words[..layout.data_words()];
        match layout.mode {
            Mode::A => unpack_928(data, &mut binary.data, bit_len)?,
            Mode::B => {
                (binary.bit_len, binary.escape) = unpack_cc_b(data, &mut binary.data, bit_len, deadline)?;
            }
        }
        (!expired(deadline)).then_some(binary)
    }
}

fn unpack_cc_b<'a>(data: &'a [u16], output: &mut [u8], capacity: usize, deadline: f64)
    -> Option<(usize, Option<&'a [u16]>)>
{
    let [920, latch @ (901 | 924), tail @ ..] = data else { return None };
    let prefix_len = tail.iter().position(|&word| word >= 900).unwrap_or(tail.len());
    let (prefix, suffix) = tail.split_at(prefix_len);
    let bit_len = if prefix.is_empty() && !suffix.is_empty() {
        0
    } else {
        unpack_byte_codewords(*latch, prefix, output, deadline).ok()? * 8
    };
    if suffix.is_empty() {
        return (bit_len == capacity).then_some((bit_len, None));
    }
    // ISO/IEC 24723 §9 and Annex C: an excluded control discards the rest
    // of that transmission, without changing any preceding valid data.
    if !escape_latch(suffix[0]) {
        return (bit_len != 0).then_some((bit_len, None));
    }
    let end = suffix.iter().position(|&w| w >= 900 && w != 913 && !escape_latch(w))
        .unwrap_or(suffix.len());
    Some((bit_len, Some(&suffix[..end])))
}

fn escape_latch(word: u16) -> bool {
    matches!(word, 900 | 901 | 902 | 924 | 926 | 927)
}

/// Inverse of the specified base-928 groups. High zero bits are part of each
/// group's width; the final group may be short and begin mid-byte.
fn unpack_928(mut words: &[u16], out: &mut [u8], bit_len: usize) -> Option<()> {
    let mut offset = 0;
    while offset < bit_len {
        let width = (bit_len - offset).min(69);
        let (group, rest) = words.split_at_checked(width / 10 + 1)?;
        words = rest;
        // Seven radix-928 digits fit within 70 bits, including out-of-range
        // values. No data-dependent shortening and no truncation of overflow.
        let mut value = 0u128;
        for &digit in group {
            if digit >= 928 {
                return None;
            }
            value = value * 928 + u128::from(digit);
        }
        if value >= (1u128 << width) {
            return None;
        }
        let mut remaining = width;
        while remaining != 0 {
            let free = 8 - offset % 8;
            let take = remaining.min(free);
            remaining -= take;
            let byte = ((value >> remaining) & ((1u128 << take) - 1)) as u8;
            *out.get_mut(offset / 8)? |= byte << (free - take);
            offset += take;
        }
    }
    words.is_empty().then_some(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::pdf417::tables::pattern;

    // Literal upper-only module banks and pre-byte-compaction bits printed by
    // pinned Zint, GTIN 13112345678906. Source quiet/offset modules removed.
    const A2: [u128; 5] = [
        0x6cdf4748f9a7a9, 0x6dd17bc9770729, 0x6d9bd7cf771769, 0x6d13d028396749, 0x691bdc2ee9074d,
    ];
    const A3: [u128; 4] = [
        0xf16c531f4cee9e774d, 0x9f1a571ef5e9ee775d, 0x99a0561c8def794759, 0xf15052176fce672751,
    ];
    const B4_901: [u128; 4] = [
        0x69d1f4edfae4ed5e08e819691, 0x6993c84829e4e9a4f894f06b1,
        0x6890920f7944c9b084c8266b9, 0x68de250e4644cde422e6716bd,
    ];
    const B4_924: [u128; 6] = [
        0x645df74c71a59d90b0f7b3645, 0x74508f4f92c49d7b3ef248745,
        0x7651e24e57e4dd991e9a70765, 0x66517bcbbcc45d4082c816665,
        0x6e517d8f44144d9be68f976e5, 0x6f5c75ef27a46d287891786f5,
    ];
    const MICRO4: [u128; 4] = [
        0x69d7eb0d7204ed37c8bf58691, 0x6998f92c7c94e98f92c7c96b1,
        0x6898ac084664c91084e7b26b9, 0x68dfba2bd9f4cde904f1056bd,
    ];

    fn at(bank: &[u128], width: usize, row: usize, x: usize, n: usize) -> Option<u32> {
        let drop = width.checked_sub(x + n)?;
        Some(((*bank.get(row)? >> drop) as u32) & ((1 << n) - 1))
    }

    fn assert_bank(
        decoder: &mut Decoder,
        bank: &[u128],
        columns: u8,
        width: usize,
        mode: Mode,
        bytes: &[u8],
        bit_len: usize,
    ) {
        let mut found = 0;
        for layout in layouts(columns).filter(|layout| usize::from(layout.rows) == bank.len()) {
            let binary = decoder.decode(layout, |r, x, n| at(bank, width, r, x, n), f64::INFINITY);
            if let Some(binary) = binary {
                found += 1;
                assert_eq!(layout.width(), width);
                assert_eq!(binary.mode, mode);
                assert_eq!(binary.bits(), (bytes, bit_len));
            }
        }
        assert_eq!(found, 1);
    }

    #[test]
    fn writer_banks_keep_exact_bits_and_unique_layouts() {
        let mut decoder = Decoder::new();
        // Stacked + [21]123: leading zeros, with five tail bits outside the seventh byte.
        assert_bank(&mut decoder, &A2, 2, 55, Mode::A, &[0x1f, 0x2a, 0xcc, 8, 0x42, 0x10, 0x84, 0x20], 59);
        // Limited + [17]010615[10]A123456: no left RAP, second radix-928 group.
        assert_bank(
            &mut decoder, &A3, 3, 72, Mode::A,
            &[0x80, 0x8b, 0xe1, 0, 0x2a, 0xb6, 0x28, 0x10, 0x84, 0x20], 78,
        );
        // Omni + [21]123 (901, including one trailing literal byte).
        assert_bank(&mut decoder, &B4_901, 4, 99, Mode::B, &[0x1f, 0x2a, 0xcc, 8, 0x42, 0x10, 0x84], 56);
        // Omni + [10]ABCDEFGHIJKL (924, no trailing literal bytes).
        assert_bank(
            &mut decoder, &B4_924, 4, 99, Mode::B,
            &[0xb0, 0x82, 0x18, 0xa3, 0x92, 0x59, 0xa7, 0xa2, 0x9a, 0xab, 0x21, 8], 96,
        );
    }

    #[test]
    fn annex_c_terminates_at_the_first_excluded_control() {
        let mut data = [0; MAX_BYTES];
        let mut check = |words, expected, ordinary: &[u8]| {
            let (bits, escape) = unpack_cc_b(words, &mut data, 72, f64::INFINITY).unwrap();
            assert_eq!(escape, expected);
            assert_eq!(bits, ordinary.len() * 8);
            assert_eq!(&data[..ordinary.len()], ordinary);
        };
        let prefix = [7, 231, 202, 129];
        let ordinary = [920, 901, 7, 231, 202, 129, 900, 1, 913, 255, 925, 2, 900, 32];
        check(&ordinary, Some(&ordinary[6..10]), &prefix);
        check(&[920, 901, 7, 231, 202, 129, 913, 255, 900, 1], None, &prefix);
        check(&[920, 924, 0, 0, 0, 0, 1, 901, 29], Some(&[901, 29][..]), &[0, 0, 0, 0, 0, 1]);
        assert!(unpack_cc_b(&[920, 900, 901, 0], &mut data, 72, f64::INFINITY).is_none());
        assert!(unpack_cc_b(&[920, 901, 7, 231, 202, 129], &mut data, 72, f64::INFINITY).is_none());
    }

    #[test]
    fn correction_budget_does_not_cover_framing_or_missing_linkage() {
        let mut decoder = Decoder::new();
        let a = layouts(2).find(|it| it.rows == 5).unwrap();
        fn decode(decoder: &mut Decoder, a: Layout, too_many: bool) -> Option<Binary<'_>> {
            decoder.decode(a, |r, x, n| {
                let original = at(&A2, a.width(), r, x, n)?;
                if n == 17 && r == 0 {
                    return None;
                }
                if n == 17 && r == 1 && x == a.word_offset(0) {
                    let cluster = (usize::from(a.cluster) + r) % 3;
                    return Some(pattern(cluster, u16::from(original == pattern(cluster, 0))));
                }
                if too_many && n == 17 && r == 2 && x == a.word_offset(0) {
                    return Some(0); // noncanonical cell: another erasure
                }
                Some(original)
            }, f64::INFINITY)
        }
        let corrected = decode(&mut decoder, a, false).unwrap();
        assert_eq!(corrected.bits(), (&[0x1f, 0x2a, 0xcc, 8, 0x42, 0x10, 0x84, 0x20][..], 59));
        assert!(decode(&mut decoder, a, true).is_none());

        let b = layouts(4).find(|it| it.mode == Mode::B && it.rows == 4).unwrap();
        // Erase the linkage word: eligibility depends on the corrected value.
        let unlinked = decoder.decode(b, |r, x, n| at(&MICRO4, b.width(), r, x, n), f64::INFINITY);
        assert!(unlinked.is_none());
        let corrected = decoder.decode(b, |r, x, n| {
            if (r, x, n) == (0, b.word_offset(0), 17) { return None; }
            at(&B4_901, b.width(), r, x, n)
        }, f64::INFINITY).unwrap();
        assert_eq!(corrected.bits(), (&[0x1f, 0x2a, 0xcc, 8, 0x42, 0x10, 0x84][..], 56));
        assert!(decoder.decode(b, |r, x, n| {
            let original = at(&B4_901, b.width(), r, x, n)?;
            Some(original ^ u32::from(r == 2 && x == b.width() - 11))
        }, f64::INFINITY).is_none());
        assert!(decoder.decode(b, |_, _, _| panic!("expired decoder sampled a row"), f64::NEG_INFINITY).is_none());
    }

    #[test]
    fn capacities_and_radix_bounds() {
        assert_eq!(layouts(1).count(), 0);
        assert_eq!(layouts(5).count(), 0);
        for (columns, count) in [(2, 14), (3, 15), (4, 16)] {
            assert_eq!(layouts(columns).count(), count);
            for layout in layouts(columns) {
                let rows = usize::from(layout.rows);
                assert!(rows * usize::from(columns) <= MAX_WORDS);
                assert!(usize::from(layout.parity) <= MAX_PARITY);
                let bits = usize::from(layout.bit_capacity);
                assert!(bits.div_ceil(8) <= MAX_BYTES);
                match layout.mode {
                    Mode::A => {
                        let rotation = |from, to| (to + 52 - from) % 52;
                        if let Some(centre) = layout.centre_rap {
                            assert_eq!(rotation(centre, layout.right_rap), 32);
                            if let Some(left) = layout.left_rap {
                                assert_eq!(rotation(left, centre), 32);
                            }
                        } else {
                            assert_eq!(rotation(layout.left_rap.unwrap(), layout.right_rap), 32);
                        }
                        let mut out = [0; MAX_BYTES];
                        assert_eq!(unpack_928(&[0; 20][..layout.data_words()], &mut out, bits), Some(()));
                        assert_eq!(out, [0; MAX_BYTES]);
                    }
                    Mode::B => {
                        assert_eq!(bits % 8, 0);
                        let bytes = bits / 8;
                        assert_eq!(layout.data_words(), 2 + bytes / 6 * 5 + bytes % 6);
                    }
                }
            }
        }
        let mut out = [0; MAX_BYTES];
        assert!(unpack_928(&[927; 6], &mut out, 59).is_none());
        assert!(unpack_928(&[0, 0, 0, 0, 0, 928], &mut out, 59).is_none());
        assert!(unpack_928(&[0; 7], &mut out, 59).is_none());
        assert!(unpack_928(&[0; 5], &mut out, 59).is_none());
    }
}
