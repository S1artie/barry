// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

//! Module-space evidence shared by the sampled decoder and image geometry.
//! Coordinates and format masks follow ISO/IEC 18004:2000 Annex M and
//! ISO/IEC 18004:2015 §§6.3, 7.9–7.10. No payload or request participates.

use crate::QrSubtype;

const MODEL1_MASK: u32 = 0x2825;
const MODEL2_MASK: u32 = 0x5412;
const MICRO_MASK: u32 = 0x4445;

const fn bch_words<const N: usize>(first: u32, parity: u32, generator: u32) -> [u32; N] {
    let mut words = [0; N];
    let mut i = 0;
    while i < N {
        let word = (first + i as u32) << parity;
        let mut remainder = word;
        let mut shift = 6;
        while shift > 0 {
            shift -= 1;
            if remainder & (1 << (parity + shift)) != 0 {
                remainder ^= generator << shift;
            }
        }
        words[i] = word | remainder;
        i += 1;
    }
    words
}

const FORMATS: [u32; 32] = bch_words(0, 10, 0x537);
const VERSIONS: [u32; 34] = bch_words(7, 12, 0x1f25);

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) struct Header {
    pub(super) subtype: QrSubtype,
    pub(super) value: i64,
    pub(super) cost: u32,
}

#[derive(Default, Clone, Copy)]
struct Observation {
    bits: u32,
    known: u32,
}

impl Observation {
    fn put(&mut self, at: usize, bit: i64) {
        if matches!(bit, 0 | 1) {
            self.known |= 1 << at;
            self.bits |= (bit as u32) << at;
        }
    }

    fn decode(self, words: &[u32], mask: u32, width: u32) -> Option<(i64, u32)> {
        let missing = width - self.known.count_ones();
        if missing > 6 {
            return None;
        }
        // Each individual BCH book has distance ≥7. Overlap between the
        // two full-QR cosets is handled separately, not by table order.
        let unmasked = self.bits ^ mask;
        words.iter().enumerate().find_map(|(i, &word)| {
            let cost = 2 * ((unmasked ^ word) & self.known).count_ones() + missing;
            (cost <= 6).then_some((i as i64, cost))
        })
    }
}

pub(super) fn full_format_xy(n: i64, bit: i64, second: bool) -> (i64, i64) {
    match (second, bit) {
        (false, 0..=5) => (8, bit),
        (false, 6) => (8, 7),
        (false, 7) => (8, 8),
        (false, 8) => (7, 8),
        (false, _) => (14 - bit, 8),
        (true, 0..=7) => (n - 1 - bit, 8),
        (true, _) => (8, n - 15 + bit),
    }
}

pub(super) fn full_header(n: i64, mut cell: impl FnMut(i64, i64) -> i64) -> Option<Header> {
    if !(21..=177).contains(&n) || n % 4 != 1 {
        return None;
    }
    let mut copies = [Observation::default(); 2];
    for (copy, observed) in copies.iter_mut().enumerate() {
        for bit in 0..15 {
            let (x, y) = full_format_xy(n, bit, copy == 1);
            observed.put(bit as usize, cell(x, y));
        }
    }
    let candidates = copies.map(|c| {
        [
            if n <= 73 { c.decode(&FORMATS, MODEL1_MASK, 15) } else { None },
            c.decode(&FORMATS, MODEL2_MASK, 15),
        ]
    });
    let empty = candidates.map(|c| c.iter().all(Option::is_none));
    let agree = |model: usize, subtype| -> Option<Header> {
        let (value, cost) = match (candidates[0][model], candidates[1][model]) {
            (Some((a, ac)), Some((b, bc))) if a == b => (a, ac + bc),
            (Some((a, ac)), None) if empty[1] => (a, ac + 7),
            (None, Some((b, bc))) if empty[0] => (b, bc + 7),
            _ => return None,
        };
        Some(Header { subtype, value, cost })
    };
    match (agree(0, QrSubtype::Model1), agree(1, QrSubtype::Model2)) {
        (None, model2) => model2,
        (model1, None) => model1,
        (Some(a), Some(b)) if a.cost != b.cost => Some(if a.cost < b.cost { a } else { b }),
        (Some(a), Some(b)) if n > 21 => {
            // An equal-distance tie needs independent, opposing structural
            // evidence. The V1 four-module extension alone is not distinctive.
            let (extensions, edge_errors) = model1_extensions(n, &mut cell);
            let (alignments, center_errors) = model2_alignments(n, &mut cell);
            let edge = extensions >= 12 && edge_errors * 5 <= extensions;
            let center = alignments >= 20 && center_errors * 5 <= alignments;
            if edge && alignments >= 20 && !center {
                Some(a)
            } else if center && extensions >= 12 && !edge {
                Some(b)
            } else {
                None
            }
        }
        _ => None,
    }
}

/// Resolve both full-QR format copies in canonical module coordinates.
pub(crate) fn full_format(n: i64, cell: impl FnMut(i64, i64) -> i64) -> Option<(QrSubtype, i64)> {
    full_header(n, cell).map(|h| (h.subtype, h.value))
}

/// Check both Model 2 version fields against a measured module side.
pub(crate) fn model2_version(n: i64, mut cell: impl FnMut(i64, i64) -> i64) -> bool {
    if !(45..=177).contains(&n) || n % 4 != 1 {
        return false;
    }
    let mut copies = [Observation::default(); 2];
    for bit in 0..18 {
        let x = n - 11 + bit % 3;
        let y = bit / 3;
        copies[0].put(bit as usize, cell(x, y));
        copies[1].put(bit as usize, cell(y, x));
    }
    let values = copies.map(|c| c.decode(&VERSIONS, 0, 18).map(|(index, _)| 7 + index));
    let version = (n - 17) / 4;
    values.contains(&Some(version)) && values.into_iter().flatten().all(|value| value == version)
}

/// ISO Micro format classes in symbol-number order; level 4 is detection only.
#[derive(Clone, Copy)]
pub(super) struct MicroLayout {
    pub(super) version: i64,
    pub(super) level: i64,
    pub(super) data: usize,
    pub(super) parity: usize,
    pub(super) reserve: usize,
}

pub(super) const MICRO_LAYOUTS: [MicroLayout; 8] = [
    MicroLayout { version: 1, level: 4, data: 3, parity: 2, reserve: 2 },
    MicroLayout { version: 2, level: 0, data: 5, parity: 5, reserve: 3 },
    MicroLayout { version: 2, level: 1, data: 4, parity: 6, reserve: 2 },
    MicroLayout { version: 3, level: 0, data: 11, parity: 6, reserve: 2 },
    MicroLayout { version: 3, level: 1, data: 9, parity: 8, reserve: 0 },
    MicroLayout { version: 4, level: 0, data: 16, parity: 8, reserve: 2 },
    MicroLayout { version: 4, level: 1, data: 14, parity: 10, reserve: 0 },
    MicroLayout { version: 4, level: 2, data: 10, parity: 14, reserve: 0 },
];

pub(super) fn micro_header(n: i64, mut cell: impl FnMut(i64, i64) -> i64) -> Option<Header> {
    if !(11..=17).contains(&n) || n % 2 == 0 {
        return None;
    }
    let mut observed = Observation::default();
    for bit in 0..15 {
        let (x, y) = if bit < 8 { (8, bit + 1) } else { (15 - bit, 8) };
        observed.put(bit as usize, cell(x, y));
    }
    let (value, cost) = observed.decode(&FORMATS, MICRO_MASK, 15)?;
    (MICRO_LAYOUTS[(value >> 2) as usize].version * 2 + 9 == n)
        .then_some(Header { subtype: QrSubtype::MicroQr, value, cost })
}

/// Resolve the single BCH copy only if its version fits the measured side.
pub(crate) fn micro_format(n: i64, cell: impl FnMut(i64, i64) -> i64) -> Option<i64> {
    micro_header(n, cell).map(|h| h.value)
}

fn compare(cell: i64, expected: i64, count: &mut (i64, i64)) {
    if matches!(cell, 0 | 1) {
        count.0 += 1;
        count.1 += i64::from(cell != expected);
    }
}

fn finder(ox: i64, oy: i64, n: i64, mut cell: impl FnMut(i64, i64) -> i64) -> (i64, i64) {
    let mut score = (0, 0);
    for dy in -1..=7i64 {
        for dx in -1..=7i64 {
            let (x, y) = (ox + dx, oy + dy);
            if (0..n).contains(&x) && (0..n).contains(&y) {
                let ring = (dx - 3).abs().max((dy - 3).abs());
                compare(cell(x, y), i64::from(ring != 2 && ring <= 3), &mut score);
            }
        }
    }
    score
}

/// Rank the pose from the three finders and timing only. These patterns
/// are identical in both full models and symmetric under transposition.
pub(super) fn full_anchor_cost(n: i64, mut cell: impl FnMut(i64, i64) -> i64) -> Option<i64> {
    let mut score = finder(0, 0, n, &mut cell);
    for (x, y) in [(n - 7, 0), (0, n - 7)] {
        let (known, errors) = finder(x, y, n, &mut cell);
        score.0 += known;
        score.1 += errors;
    }
    for at in 8..n - 8 {
        let expected = 1 - at % 2;
        compare(cell(at, 6), expected, &mut score);
        compare(cell(6, at), expected, &mut score);
    }
    // Three clipped 8×8 finders/separators and the two timing segments.
    let total = 3 * 64 + 2 * (n - 16);
    (score.0 >= 100 && score.1 * 5 <= score.0).then_some(4 * score.1 + total - score.0)
}

pub(super) fn micro_anchors(n: i64, mut cell: impl FnMut(i64, i64) -> i64) -> bool {
    let (known, errors) = finder(0, 0, n, &mut cell);
    if known < 40 || errors * 5 > known {
        return false;
    }
    for horizontal in [true, false] {
        let mut score = (0, 0);
        for at in 8..n {
            let value = if horizontal { cell(at, 0) } else { cell(0, at) };
            compare(value, 1 - at % 2, &mut score);
        }
        if score.0 < (n - 7) / 2 || score.1 * 3 > score.0 {
            return false;
        }
    }
    true
}

/// Zero-based origins of eight-module extension stripes, measured from the
/// lower right as in Annex M's placement figures. The two axes use the same origins.
pub(crate) fn extension_origins(n: i64) -> impl Iterator<Item = i64> {
    (13..=n - 12).rev().step_by(8)
}

/// Return (known, mismatches) for the better of the two legal Annex M extension patterns.
pub(crate) fn model1_extensions(n: i64, mut cell: impl FnMut(i64, i64) -> i64) -> (i64, i64) {
    if !(21..=73).contains(&n) || n % 4 != 1 {
        return (0, 0);
    }
    let mut current = (0, 0);
    for dy in 0..2 {
        for dx in 0..2 {
            compare(cell(n - 2 + dx, n - 2 + dy), dx & dy, &mut current);
        }
    }
    let mut legacy = current;
    for base in extension_origins(n) {
        for edge in 0..2 {
            for along in 0..4 {
                let alt = edge | i64::from(matches!(along, 0 | 3));
                for value in [cell(n - 2 + edge, base + along), cell(base + along, n - 2 + edge)] {
                    compare(value, edge, &mut current);
                    compare(value, alt, &mut legacy);
                }
            }
        }
    }
    (current.0, current.1.min(legacy.1))
}

/// ISO/IEC 18004:2015 Annex E alignment centers; only `count` entries are active.
pub(crate) fn alignment_positions(version: i64) -> ([i64; 7], usize) {
    let mut centers = [0; 7];
    if !(2..=40).contains(&version) {
        return (centers, 0);
    }
    let count = (version / 7 + 2) as usize;
    let step = if version == 32 {
        26
    } else {
        ((version * 4 + count as i64 * 2 + 1) / (count as i64 * 2 - 2)) * 2
    };
    centers[0] = 6;
    for (i, center) in centers[1..count].iter_mut().rev().enumerate() {
        *center = version * 4 + 10 - i as i64 * step;
    }
    (centers, count)
}

/// Return (known, mismatches) for Model 2's independent alignment patterns.
pub(crate) fn model2_alignments(n: i64, mut cell: impl FnMut(i64, i64) -> i64) -> (i64, i64) {
    if !(25..=177).contains(&n) || n % 4 != 1 {
        return (0, 0);
    }
    let (centers, count) = alignment_positions((n - 17) / 4);
    let mut score = (0, 0);
    for (row, &y) in centers[..count].iter().enumerate() {
        for (col, &x) in centers[..count].iter().enumerate() {
            if row == 0 && (col == 0 || col == count - 1) || row == count - 1 && col == 0 {
                continue;
            }
            for dy in -2..=2i64 {
                for dx in -2..=2i64 {
                    let dark = dx.abs().max(dy.abs()) != 1;
                    compare(cell(x + dx, y + dy), i64::from(dark), &mut score);
                }
            }
        }
    }
    score
}
