// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

use super::*;
use crate::{DataBarSubtype, DataBarSubtypeSet};

// Full row banks from the pinned Zint 2.15.0 writer; normal row height is
// represented independently by an explicit interval. Separator bits are
// measured from the literal bank, never inferred from decoded data.
const STACKED: [u128; 3] = [0x144417005dcea, 0x2aae8aeaa650, 0x29bb97f1c699d];
const STACKED_OMNI: [u128; 5] = [
    0x144417005dcea, 0x3bbe8aaa2310, 0x155555555550, 0x244680a39660, 0x29bb97f1c699d,
];
const REVERSED_SHORT: [u128; 9] = [
    0x1770cbfc2c86f67deaf818963d, 0x8f34029379098215054769c0, 0x1555555555555555555555550,
    0xc42840290235ece25028cfa0, 0x2f3bd73fd6fdca131d0fc73052, 0xc42840290235ece25028cfa0,
    0x1555555555555555555555550, 0x398f52a910bb886cd00400000, 0x146708c02ef4477932ff9a0000,
];
const SPECIAL: [u128; 5] = [
    0x162c1bfc2f1115b1c2f039c115, 0x1d3e40290eeea4e3d0a863ee0, 0x1555555555555555555555550,
    0x11ea814bb7e0000000000000, 0x9ee147e14481a000000000000,
];
const MAXIMUM: [u128; 41] = [
    0x8eef5fe1586c2, 0x1110a014a7930, 0xaaaaaaaaaaa0, 0x182150aa769c0, 0x167deaf008963d,
    0x182150aa769c0, 0xaaaaaaaaaaa0, 0xbe62814ac300, 0x9419c7e153cfa, 0xbe62814ac300,
    0xaaaaaaaaaaa0, 0x987d0a8711d0, 0x156782f038ee25, 0x987d0a8711d0, 0xaaaaaaaaaaa0,
    0x13a0a854a1710, 0x8c5f47815e8e2, 0x13a0a854a1710, 0xaaaaaaaaaaa0, 0x7375008433b0,
    0x178c8aff3bcc45, 0x7375008433b0, 0xaaaaaaaaaaa0, 0x1073a954b82e0, 0xaf8c460147d1a,
    0x1073a954b82e0, 0xaaaaaaaaaaa0, 0x5e6d0547d4c0, 0x17a192f8182b3d, 0x5e6d0547d4c0,
    0xaaaaaaaaaaa0, 0x390a02a9c660, 0xbc6f4fc16399a, 0x390a02a9c660, 0xaaaaaaaaaaa0,
    0x190bd00478eb0, 0x146f42ff987145, 0x190bd00478eb0, 0xaaaaaaaaaaa0, 0x21ca2aaa6600,
    0xbde34c01599fa,
];

fn bits(packed: u128, width: usize) -> Vec<u8> {
    (0..width).rev().map(|i| ((packed >> i) & 1) as u8).collect()
}

fn runs(bits: &[u8]) -> Vec<f64> {
    let first = bits.iter().position(|&bit| bit == 1).unwrap();
    let last = bits.iter().rposition(|&bit| bit == 1).unwrap();
    bits[first..=last].chunk_by(|a, b| a == b).map(|run| 2.7 * run.len() as f64).collect()
}

fn with_rows<R>(bank: &[u128], width: usize, last_width: usize, gap_rows: usize,
                exercise: impl FnOnce(&mut [Row<'_>], &mut [Gap<'_>]) -> R) -> R {
    let bits = bank.iter().map(|&packed| bits(packed, width)).collect::<Vec<_>>();
    let lines = bits.iter().step_by(gap_rows + 1).map(|row| runs(row)).collect::<Vec<_>>();
    let reversals = lines.iter().map(|line| line.iter().rev().copied().collect::<Vec<_>>()).collect::<Vec<_>>();
    let row_height = if width == 50 && gap_rows == 1 { 5.0 } else { 34.0 } * 2.7;
    let gap_height = gap_rows as f64 * 2.7;
    let samples = lines.iter().zip(&reversals).enumerate().map(|(i, (line, reverse))| {
        let top = i as f64 * (row_height + gap_height);
        [Profile { y: top + 0.25 * row_height, runs: line, reverse: false },
         Profile { y: top + 0.75 * row_height, runs: reverse, reverse: true }]
    }).collect::<Vec<_>>();
    let mut rows = bits.iter().step_by(gap_rows + 1).zip(&samples).enumerate().map(|(i, (row, profiles))| {
        let top = i as f64 * (row_height + gap_height);
        let limit = if i + 1 == samples.len() { last_width } else { width };
        Row { left: 15.0, top, bottom: top + row_height, pitch: 2.7, slope: 0.04,
              bits: &row[..limit], profiles }
    }).collect::<Vec<_>>();
    let sep = bits.chunks(gap_rows + 1).take(rows.len() - 1)
        .map(|part| part[1..].iter().map(Vec::as_slice).collect::<Vec<_>>()).collect::<Vec<_>>();
    let mut gaps = sep.iter().map(|strips| Gap { strips, contact: true }).collect::<Vec<_>>();
    exercise(&mut rows, &mut gaps)
}

fn check(result: Option<Assembly>, layout: DataBarLayout, rows: u8, text: &[u8]) {
    let result = result.unwrap_or_else(|| panic!("expected {layout:?} with {rows} rows"));
    assert_eq!((result.layout, result.rows, result.votes, result.scanlines), (layout, rows, 2, 2));
    assert!(!result.message.linked());
    assert_eq!(result.message.text(), text);
}

#[test]
fn recognizes_both_fixed_separator_structures() {
    let stacked = DataBarSubtypeSet::EMPTY.with(DataBarSubtype::Stacked);
    let stacked_omni = DataBarSubtypeSet::EMPTY.with(DataBarSubtype::StackedOmnidirectional);
    for (bank, separators, layout, accepted, excluded) in [
        (&STACKED[..], 1, DataBarLayout::Stacked, stacked, stacked_omni),
        (&STACKED_OMNI[..], 3, DataBarLayout::StackedOmnidirectional, stacked_omni, stacked),
    ] {
        with_rows(bank, 50, 50, separators, |rows, gaps| {
            let observed = structural_layout(rows, gaps).unwrap();
            assert_eq!(observed, layout);
            assert!(observed.matches(accepted));
            assert!(!observed.matches(excluded));
            check(assemble(rows, gaps, f64::INFINITY), layout, 2, b"0101234567890128");
            let mut erased = [[2; 50]; 3];
            for (slot, original) in erased.iter_mut().zip(gaps[0].strips) {
                slot[11..].copy_from_slice(&original[11..]);
            }
            let strips = erased.each_ref().map(|strip| &strip[..]);
            let unresolved = [Gap { strips: &strips[..separators], contact: gaps[0].contact }];
            let observed = structural_layout(rows, &unresolved).unwrap();
            assert_eq!(observed, DataBarLayout::StackedUnspecified);
            assert!(observed.matches(accepted));
            assert!(observed.matches(excluded));
            check(assemble(rows, &unresolved, f64::INFINITY), DataBarLayout::StackedUnspecified, 2, b"0101234567890128");
        });
    }
}

#[test]
fn decodes_reversed_short_special_and_maximum_rows() {
    for (bank, width, last, count, text) in [
        (&REVERSED_SHORT[..], 102, 85, 3, &b"010131123456789410ABCDE12345"[..]),
        // The special last row has two light modules before the first bar and
        // one after the final bar: its [2,53) dark extent is not its width.
        (&SPECIAL[..], 102, 54, 2, &b"01913112345678973103000123"[..]),
        (&MAXIMUM[..], 53, 53, 11, &b"01013112345678949112345678901234567890123456789012345678901234567890123456"[..]),
    ] {
        with_rows(bank, width, last, 3, |rows, gaps| {
            check(assemble(rows, gaps, f64::INFINITY), DataBarLayout::ExpandedStacked, count, text);
            assert!(assemble(&rows[..rows.len()-1], &gaps[..gaps.len()-1], f64::INFINITY).is_none());
        });
    }
}

#[test]
fn requires_contiguous_rows_and_independent_samples() {
    with_rows(&STACKED, 50, 50, 1, |rows, gaps| {
        assert!(assemble(rows, gaps, -1.).is_none());
        let old_top = rows[1].top;
        rows[1].top += 14.0;
        assert!(assemble(rows, gaps, f64::INFINITY).is_none());
        rows[1].top = old_top;
        let old_left = rows[1].left;
        rows[1].left += 10.0;
        assert!(assemble(rows, gaps, f64::INFINITY).is_none());
        rows[1].left = old_left;
        let old_slope = rows[1].slope;
        rows[1].slope += 0.25;
        assert!(assemble(rows, gaps, f64::INFINITY).is_none());
        rows[1].slope = old_slope;
        gaps[0].contact = false;
        assert!(assemble(rows, gaps, f64::INFINITY).is_none());
        gaps[0].contact = true;
        let old = rows[0].profiles;
        rows[0].profiles = &old[..1];
        assert!(assemble(rows, gaps, f64::INFINITY).is_none());
    });
    let blank = [STACKED[0], 0, STACKED[2]];
    with_rows(&blank, 50, 50, 1, |rows, gaps| {
        assert_eq!(structural_layout(rows, gaps), None);
        assert!(assemble(rows, gaps, f64::INFINITY).is_none());
    });
}

#[test]
fn discards_conflicting_verified_profile_sets() {
    let vote = consensus(DataBarLayout::Stacked, 2, 3, f64::INFINITY, |i| {
        Some(PrimaryMessage::Fixed(fixed::FixedPrimary {
            text: if i == 2 { *b"0101311234567894" } else { *b"0101234567890128" }, linked: false,
        }))
    });
    assert!(vote.is_none());
}
