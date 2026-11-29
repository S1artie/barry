// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT AND BSD-3-Clause
// Copyright (c) 2026 Barry contributors

use super::{modules, rank};
use super::payload::{self, ExpandedPayload};

pub(super) const MAX_BLOCKS: usize = 11;

// ISO 24724 Tables 12–16, cross-checked against pinned Zint backend/rss.h.
// See NOTICE-PDF417 for immutable table attribution. Weight rows follow the
// finder number; their entries are consecutive powers of 3 modulo 211.
const FINDERS: [[u8; 5]; 12] = [
    [1, 8, 4, 1, 1], [1, 1, 4, 8, 1],
    [3, 6, 4, 1, 1], [1, 1, 4, 6, 3],
    [3, 4, 6, 1, 1], [1, 1, 6, 4, 3],
    [3, 2, 8, 1, 1], [1, 1, 8, 2, 3],
    [2, 6, 5, 1, 1], [1, 1, 5, 6, 2],
    [2, 2, 9, 1, 1], [1, 1, 9, 2, 2],
];
const SEQUENCE: [&[u8]; MAX_BLOCKS - 1] = [
    &[1, 2], &[1, 4, 3], &[1, 6, 3, 8], &[1, 10, 3, 8, 5],
    &[1, 10, 3, 8, 7, 12], &[1, 10, 3, 8, 9, 12, 11],
    &[1, 2, 3, 4, 5, 6, 7, 8], &[1, 2, 3, 4, 5, 6, 7, 10, 9],
    &[1, 2, 3, 4, 5, 6, 7, 10, 11, 12], &[1, 2, 3, 4, 5, 8, 7, 10, 9, 12, 11],
];

pub(super) fn finder_sequence(blocks: usize) -> Option<&'static [u8]> {
    SEQUENCE.get(blocks.checked_sub(2)?).copied()
}
const OFFSETS: [u32; 5] = [0, 348, 1388, 2948, 3988];
const EVEN_COUNT: [u32; 5] = [4, 20, 52, 104, 204];
const MAX_ODD: [u8; 5] = [7, 5, 4, 3, 1];

const fn weights() -> [[u16; 8]; 23] {
    let mut out = [[0; 8]; 23];
    let mut i = 0;
    let mut v = 1;
    while i < 184 {
        out[i / 8][i % 8] = v;
        v = v * 3 % 211;
        i += 1;
    }
    out
}
const WEIGHTS: [[u16; 8]; 23] = weights();

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) struct Character {
    pub(super) value: u16,
    // Reused by the checksum without measuring or normalizing again.
    widths: [u8; 8],
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) struct Block {
    pub(super) finder: u8,
    pub(super) left: Character,
    pub(super) right: Option<Character>,
}

impl Block {
    pub(super) const EMPTY: Self = Self {
        finder: 0,
        left: Character { value: 0, widths: [0; 8] },
        right: None,
    };
}

fn character(mut widths: [u8; 8], reversed: bool) -> Option<Character> {
    if reversed {
        widths.reverse();
    }
    let odd = [widths[0], widths[2], widths[4], widths[6]];
    let even = [widths[1], widths[3], widths[5], widths[7]];
    let group = match odd.iter().sum::<u8>() {
        12 => 0,
        10 => 1,
        8 => 2,
        6 => 3,
        4 => 4,
        _ => return None,
    };
    let even_rank = rank(&even, 9 - MAX_ODD[group], false)?;
    if even_rank >= EVEN_COUNT[group] {
        return None;
    }
    let value = OFFSETS[group] + rank(&odd, MAX_ODD[group], true)? * EVEN_COUNT[group] + even_rank;
    let limit = OFFSETS.get(group + 1).copied().unwrap_or(4192);
    (value < limit).then_some(Character { value: value as u16, widths })
}

pub(super) fn finder(runs: &[f64], pitch: f64) -> Option<u8> {
    let widths = modules::<5>(runs, 15, pitch)?;
    Some(FINDERS.iter().position(|pattern| pattern == &widths)? as u8 + 1)
}

/// A row may start anywhere in a legal finder sequence except that dark or
/// extended leading guards can only occur after an earlier data row.
pub(super) fn finder_segment(finders: &[u8], interior: bool, terminal: bool) -> bool {
    SEQUENCE.iter().any(|sequence| {
        sequence.windows(finders.len()).enumerate().any(|(i, window)| {
            (!interior || i > 0) && (!terminal || i + finders.len() == sequence.len())
                && window == finders
        })
    })
}

fn block_characters(runs: &[f64], pitch: f64, short: bool) -> Option<(Character, Option<Character>)> {
    let left = character(modules::<8>(&runs[..8], 17, pitch)?, false)?;
    let right = if short {
        None
    } else {
        Some(character(modules::<8>(&runs[13..21], 17, pitch)?, true)?)
    };
    Some((left, right))
}

pub(super) fn row_characters(mut runs: &[f64], pitch: f64, blocks: usize, short: bool) -> Option<()> {
    for i in 0..blocks {
        let last_short = short && i + 1 == blocks;
        block_characters(runs, pitch, last_short)?;
        runs = &runs[if last_short { 13 } else { 21 }..];
    }
    Some(())
}

/// Parse a sequence of complete blocks followed, optionally, by one left-only
/// block. The run order is already the logical row direction, excluding guards.
pub(super) fn measure_blocks(mut runs: &[f64], pitch: f64, out: &mut [Block]) -> Option<()> {
    let (complete, rem) = (runs.len() / 21, runs.len() % 21);
    if !matches!(rem, 0 | 13) || complete + usize::from(rem != 0) != out.len() {
        return None;
    }
    for (i, slot) in out.iter_mut().enumerate() {
        let finder = finder(&runs[8..13], pitch)?;
        let (left, right) = block_characters(runs, pitch, i == complete)?;
        *slot = Block { finder, left, right };
        runs = &runs[if right.is_some() { 21 } else { 13 }..];
    }
    Some(())
}

fn weighted(character: Character, index: usize) -> u32 {
    character.widths.iter().zip(WEIGHTS[index]).map(|(&w, c)| u32::from(u16::from(w) * c)).sum()
}

/// Check the exact finder sequence, character count and independent mod-211
/// checksum before any compressed or general-purpose data is interpreted.
pub(super) fn decode_blocks(blocks: &[Block]) -> Option<ExpandedPayload> {
    let sequence = finder_sequence(blocks.len())?;
    let mut data = [0; 2 * MAX_BLOCKS - 1];
    let mut count = 0;
    let mut checksum = 0;
    for (i, (block, &finder)) in blocks.iter().zip(sequence).enumerate() {
        if block.finder != finder {
            return None;
        }
        let index = usize::from(finder) * 2;
        if i > 0 {
            data[count] = block.left.value;
            count += 1;
            checksum += weighted(block.left, index - 3);
        }
        if let Some(right) = block.right {
            data[count] = right.value;
            count += 1;
            checksum += weighted(right, index - 2);
        } else if i + 1 != blocks.len() {
            return None;
        }
    }
    let expected = 211 * (count.checked_sub(3)? as u32) + checksum % 211;
    if u32::from(blocks[0].left.value) != expected {
        return None;
    }
    payload::expanded(&data[..count])
}

pub(super) fn single_row(runs: &[f64]) -> Option<ExpandedPayload> {
    let (count, short, guard_right) = (2..=MAX_BLOCKS).find_map(|count| {
        let guard_right = if count % 2 == 0 { 2 } else { 1 };
        [false, true].into_iter().find_map(|short| {
            (runs.len() == 1 + 21 * count + guard_right - if short { 8 } else { 0 })
                .then_some((count, short, guard_right))
        })
    })?;
    let nominal = 49 * count + 1 + guard_right - if short { 17 } else { 0 };
    let pitch = runs.iter().sum::<f64>() / nominal as f64;
    modules::<1>(&runs[..1], 1, pitch)?;
    let end = runs.len() - guard_right;
    if guard_right == 1 {
        modules::<1>(&runs[end..], 1, pitch)?;
    } else {
        modules::<2>(&runs[end..], 2, pitch)?;
    }
    let mut blocks = [Block::EMPTY; MAX_BLOCKS];
    measure_blocks(&runs[1..end], pitch, &mut blocks[..count])?;
    decode_blocks(&blocks[..count])
}

#[cfg(test)]
mod tests {
    use super::*;

    // From pinned Zint DataBar Expanded writer rows, starting at the first dark
    // guard. Exact scanner messages are literal recipe data, not Zint HRT.
    const GENERAL: [u8; 45] = [
        1, 2, 2, 3, 1, 6, 1, 1, 1, 1, 8, 4, 1, 1, 1, 3, 1, 7, 1, 1, 2, 1, 1,
        1, 6, 2, 4, 1, 1, 1, 1, 1, 4, 8, 1, 3, 3, 1, 5, 2, 1, 1, 1, 1, 1,
    ];
    const WEIGHT: [u8; 65] = [
        1, 1, 2, 3, 1, 1, 2, 5, 2, 1, 8, 4, 1, 1, 4, 3, 1, 3, 1, 3, 1, 1,
        1, 1, 2, 1, 2, 3, 3, 4, 1, 1, 4, 6, 3, 2, 3, 5, 1, 3, 1, 1, 1, 2,
        4, 1, 3, 4, 1, 1, 1, 3, 6, 4, 1, 1, 1, 3, 1, 2, 1, 6, 2, 1, 1,
    ];

    #[test]
    fn recovers_measured_characters_and_exact_weight_header() {
        let general = GENERAL.map(|w| f64::from(w) * 2.2);
        let weight = WEIGHT.map(|w| f64::from(w) * 3.7);
        assert_eq!(single_row(&general).unwrap().bytes(), b"10ABC");
        assert_eq!(single_row(&weight).unwrap().bytes(), b"01913112345678973103000123");
    }

    #[test]
    fn rejects_legal_modified_check_with_intact_finders() {
        let mut runs = GENERAL.map(f64::from);
        // Exchange two odd widths of the check character. Its width sum,
        // group, legality and finder survive, but its value changes.
        runs.swap(1, 3);
        assert!(single_row(&runs).is_none());
    }
}
