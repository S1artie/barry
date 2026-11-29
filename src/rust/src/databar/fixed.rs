// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

//! Sampled fixed-content DataBar primaries (ISO/IEC 24724, clauses 5–6).

use super::{gtin, modules, rank};

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(super) struct FixedPrimary {
    pub(super) text: [u8; 16],
    pub(super) linked: bool,
}

/// A decoded pair and finder from one data row, not a checksum-verified symbol.
#[derive(Clone, Copy, Debug)]
pub(super) struct OmniHalf {
    pub(super) pitch: f64,
    pub(super) finder: u8,
    left: bool,
    pair: u32,
    check: u32,
}

impl OmniHalf {
    pub(super) fn same_pair(self, other: Self) -> bool {
        (self.left, self.finder, self.pair, self.check) ==
            (other.left, other.finder, other.pair, other.check)
    }
}

const OMNI_RADIX: u64 = 4_537_077;
const OMNI_LINKAGE: u64 = 10_000_000_000_000;
const OMNI_OUTSIDE_END: u32 = 2841;
const OMNI_INSIDE_END: u32 = 1597;
const LIMITED_RADIX: u32 = 2_013_571;
const LIMITED_LINKAGE: u64 = 2_015_133_531_096;
const LIMITED_GTIN_END: u64 = 2_000_000_000_000;

#[derive(Clone, Copy)]
struct Group {
    odd_modules: u8,
    odd_max: u8,
    even_max: u8,
    stride: u32,
    offset: u32,
}

const fn group(odd_modules: u8, odd_max: u8, even_max: u8, stride: u32, offset: u32) -> Group {
    Group {
        odd_modules,
        odd_max,
        even_max,
        stride,
        offset,
    }
}

// ISO/IEC 24724 character groups, finder patterns and checksum weights;
// cross-checked against Zint 2.15.0 backend/rss.h (see NOTICE-PDF417).
const OMNI_OUTSIDE: [Group; 5] = [
    group(12, 8, 1, 1, 0),
    group(10, 6, 3, 10, 161),
    group(8, 4, 5, 34, 961),
    group(6, 3, 6, 70, 2015),
    group(4, 1, 8, 126, 2715),
];
const OMNI_INSIDE: [Group; 4] = [
    group(5, 2, 7, 4, 0),
    group(7, 4, 5, 20, 336),
    group(9, 6, 3, 48, 1036),
    group(11, 8, 1, 81, 1516),
];
const OMNI_FINDERS: [[u8; 5]; 9] = [
    [3, 8, 2, 1, 1],
    [3, 5, 5, 1, 1],
    [3, 3, 7, 1, 1],
    [3, 1, 9, 1, 1],
    [2, 7, 4, 1, 1],
    [2, 5, 6, 1, 1],
    [2, 3, 8, 1, 1],
    [1, 5, 7, 1, 1],
    [1, 3, 9, 1, 1],
];
const OMNI_WEIGHTS: [[[u8; 8]; 2]; 2] = [
    [[1, 3, 9, 27, 2, 6, 18, 54], [4, 12, 36, 29, 8, 24, 72, 58]],
    [[16, 48, 65, 37, 32, 17, 51, 74], [64, 34, 23, 69, 49, 68, 46, 59]],
];
const LIMITED_GROUPS: [Group; 7] = [
    group(17, 6, 3, 28, 0),
    group(13, 5, 4, 728, 183064),
    group(9, 3, 6, 6454, 820064),
    group(15, 5, 4, 203, 1000776),
    group(11, 4, 5, 2408, 1491021),
    group(19, 8, 1, 1, 1979845),
    group(7, 1, 8, 16632, 1996939),
];
const LIMITED_WEIGHTS: [[u8; 14]; 2] = [
    [1, 3, 9, 27, 81, 65, 17, 51, 64, 14, 42, 37, 22, 66],
    [20, 60, 2, 6, 18, 54, 73, 41, 34, 13, 39, 28, 84, 74],
];
const LIMITED_CHECKS: [[u8; 14]; 89] = [
    [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 3, 3, 1, 1],
    [1, 1, 1, 1, 1, 1, 1, 1, 1, 2, 3, 2, 1, 1],
    [1, 1, 1, 1, 1, 1, 1, 1, 1, 3, 3, 1, 1, 1],
    [1, 1, 1, 1, 1, 1, 1, 2, 1, 1, 3, 2, 1, 1],
    [1, 1, 1, 1, 1, 1, 1, 2, 1, 2, 3, 1, 1, 1],
    [1, 1, 1, 1, 1, 1, 1, 3, 1, 1, 3, 1, 1, 1],
    [1, 1, 1, 1, 1, 2, 1, 1, 1, 1, 3, 2, 1, 1],
    [1, 1, 1, 1, 1, 2, 1, 1, 1, 2, 3, 1, 1, 1],
    [1, 1, 1, 1, 1, 2, 1, 2, 1, 1, 3, 1, 1, 1],
    [1, 1, 1, 1, 1, 3, 1, 1, 1, 1, 3, 1, 1, 1],
    [1, 1, 1, 2, 1, 1, 1, 1, 1, 1, 3, 2, 1, 1],
    [1, 1, 1, 2, 1, 1, 1, 1, 1, 2, 3, 1, 1, 1],
    [1, 1, 1, 2, 1, 1, 1, 2, 1, 1, 3, 1, 1, 1],
    [1, 1, 1, 2, 1, 2, 1, 1, 1, 1, 3, 1, 1, 1],
    [1, 1, 1, 3, 1, 1, 1, 1, 1, 1, 3, 1, 1, 1],
    [1, 2, 1, 1, 1, 1, 1, 1, 1, 1, 3, 2, 1, 1],
    [1, 2, 1, 1, 1, 1, 1, 1, 1, 2, 3, 1, 1, 1],
    [1, 2, 1, 1, 1, 1, 1, 2, 1, 1, 3, 1, 1, 1],
    [1, 2, 1, 1, 1, 2, 1, 1, 1, 1, 3, 1, 1, 1],
    [1, 2, 1, 2, 1, 1, 1, 1, 1, 1, 3, 1, 1, 1],
    [1, 3, 1, 1, 1, 1, 1, 1, 1, 1, 3, 1, 1, 1],
    [1, 1, 1, 1, 1, 1, 1, 2, 1, 2, 3, 1, 1, 1],
    [1, 1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 1, 1, 1],
    [1, 1, 1, 1, 1, 1, 1, 1, 2, 3, 2, 1, 1, 1],
    [1, 1, 1, 1, 1, 1, 1, 2, 2, 1, 2, 2, 1, 1],
    [1, 1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 1, 1, 1],
    [1, 1, 1, 1, 1, 1, 1, 3, 2, 1, 2, 1, 1, 1],
    [1, 1, 1, 1, 1, 2, 1, 1, 2, 1, 2, 2, 1, 1],
    [1, 1, 1, 1, 1, 2, 1, 1, 2, 2, 2, 1, 1, 1],
    [1, 1, 1, 1, 1, 2, 1, 2, 2, 1, 2, 1, 1, 1],
    [1, 1, 1, 1, 1, 3, 1, 1, 2, 1, 2, 1, 1, 1],
    [1, 1, 1, 2, 1, 1, 1, 1, 2, 1, 2, 2, 1, 1],
    [1, 1, 1, 2, 1, 1, 1, 1, 2, 2, 2, 1, 1, 1],
    [1, 1, 1, 2, 1, 1, 1, 2, 2, 1, 2, 1, 1, 1],
    [1, 1, 1, 2, 1, 2, 1, 1, 2, 1, 2, 1, 1, 1],
    [1, 1, 1, 3, 1, 1, 1, 1, 2, 1, 2, 1, 1, 1],
    [1, 2, 1, 1, 1, 1, 1, 1, 2, 1, 2, 2, 1, 1],
    [1, 2, 1, 1, 1, 1, 1, 1, 2, 2, 2, 1, 1, 1],
    [1, 2, 1, 1, 1, 1, 1, 2, 2, 1, 2, 1, 1, 1],
    [1, 2, 1, 1, 1, 2, 1, 1, 2, 1, 2, 1, 1, 1],
    [1, 2, 1, 2, 1, 1, 1, 1, 2, 1, 2, 1, 1, 1],
    [1, 3, 1, 1, 1, 1, 1, 1, 2, 1, 2, 1, 1, 1],
    [1, 1, 1, 1, 1, 1, 1, 1, 3, 1, 1, 3, 1, 1],
    [1, 1, 1, 1, 1, 1, 1, 1, 3, 2, 1, 2, 1, 1],
    [1, 1, 1, 1, 1, 1, 1, 2, 3, 1, 1, 2, 1, 1],
    [1, 1, 1, 2, 1, 1, 1, 1, 3, 1, 1, 2, 1, 1],
    [1, 2, 1, 1, 1, 1, 1, 1, 3, 1, 1, 2, 1, 1],
    [1, 1, 1, 1, 1, 1, 2, 1, 1, 1, 2, 3, 1, 1],
    [1, 1, 1, 1, 1, 1, 2, 1, 1, 2, 2, 2, 1, 1],
    [1, 1, 1, 1, 1, 1, 2, 1, 1, 3, 2, 1, 1, 1],
    [1, 1, 1, 1, 1, 1, 2, 2, 1, 1, 2, 2, 1, 1],
    [1, 1, 1, 2, 1, 1, 2, 1, 1, 1, 2, 2, 1, 1],
    [1, 1, 1, 2, 1, 1, 2, 1, 1, 2, 2, 1, 1, 1],
    [1, 1, 1, 2, 1, 1, 2, 2, 1, 1, 2, 1, 1, 1],
    [1, 1, 1, 2, 1, 2, 2, 1, 1, 1, 2, 1, 1, 1],
    [1, 1, 1, 3, 1, 1, 2, 1, 1, 1, 2, 1, 1, 1],
    [1, 2, 1, 1, 1, 1, 2, 1, 1, 1, 2, 2, 1, 1],
    [1, 2, 1, 1, 1, 1, 2, 1, 1, 2, 2, 1, 1, 1],
    [1, 2, 1, 2, 1, 1, 2, 1, 1, 1, 2, 1, 1, 1],
    [1, 1, 1, 1, 2, 1, 1, 1, 1, 1, 2, 3, 1, 1],
    [1, 1, 1, 1, 2, 1, 1, 1, 1, 2, 2, 2, 1, 1],
    [1, 1, 1, 1, 2, 1, 1, 1, 1, 3, 2, 1, 1, 1],
    [1, 1, 1, 1, 2, 1, 1, 2, 1, 1, 2, 2, 1, 1],
    [1, 1, 1, 1, 2, 1, 1, 2, 1, 2, 2, 1, 1, 1],
    [1, 1, 1, 1, 2, 2, 1, 1, 1, 1, 2, 2, 1, 1],
    [1, 2, 1, 1, 2, 1, 1, 1, 1, 1, 2, 2, 1, 1],
    [1, 2, 1, 1, 2, 1, 1, 1, 1, 2, 2, 1, 1, 1],
    [1, 2, 1, 1, 2, 1, 1, 2, 1, 1, 2, 1, 1, 1],
    [1, 2, 1, 1, 2, 2, 1, 1, 1, 1, 2, 1, 1, 1],
    [1, 2, 1, 2, 2, 1, 1, 1, 1, 1, 2, 1, 1, 1],
    [1, 3, 1, 1, 2, 1, 1, 1, 1, 1, 2, 1, 1, 1],
    [1, 1, 2, 1, 1, 1, 1, 1, 1, 1, 2, 3, 1, 1],
    [1, 1, 2, 1, 1, 1, 1, 1, 1, 2, 2, 2, 1, 1],
    [1, 1, 2, 1, 1, 1, 1, 1, 1, 3, 2, 1, 1, 1],
    [1, 1, 2, 1, 1, 1, 1, 2, 1, 1, 2, 2, 1, 1],
    [1, 1, 2, 1, 1, 1, 1, 2, 1, 2, 2, 1, 1, 1],
    [1, 1, 2, 1, 1, 1, 1, 3, 1, 1, 2, 1, 1, 1],
    [1, 1, 2, 1, 1, 2, 1, 1, 1, 1, 2, 2, 1, 1],
    [1, 1, 2, 1, 1, 2, 1, 1, 1, 2, 2, 1, 1, 1],
    [1, 1, 2, 2, 1, 1, 1, 1, 1, 1, 2, 2, 1, 1],
    [2, 1, 1, 1, 1, 1, 1, 1, 1, 2, 2, 2, 1, 1],
    [2, 1, 1, 1, 1, 1, 1, 1, 1, 3, 2, 1, 1, 1],
    [2, 1, 1, 1, 1, 1, 1, 2, 1, 1, 2, 2, 1, 1],
    [2, 1, 1, 1, 1, 1, 1, 2, 1, 2, 2, 1, 1, 1],
    [2, 1, 1, 1, 1, 1, 1, 3, 1, 1, 2, 1, 1, 1],
    [2, 1, 1, 1, 1, 2, 1, 1, 1, 1, 2, 2, 1, 1],
    [2, 1, 1, 1, 1, 2, 1, 2, 1, 1, 2, 1, 1, 1],
    [2, 1, 1, 2, 1, 1, 1, 1, 1, 2, 2, 1, 1, 1],
    [2, 1, 1, 1, 1, 1, 1, 1, 2, 2, 1, 2, 1, 1],
];

/// Decode the common single-row encoding of Omnidirectional and Truncated.
pub(super) fn omni(runs: &[f64]) -> Option<FixedPrimary> {
    let (left, right) = omni_pairs(runs)?;
    combine(left, right)
}

/// Observation of both finders and their legal neighboring characters without
/// comparing the symbol checksum, which is not a localization prerequisite.
pub(super) fn omni_structure(runs: &[f64]) -> bool {
    omni_pairs(runs).is_some()
}

fn omni_pairs(runs: &[f64]) -> Option<(OmniHalf, OmniHalf)> {
    if runs.len() != 45 {
        return None;
    }
    // The 96-module row begins with a light guard before the sampled dark run.
    let pitch = row_pitch(runs, 95);
    if !unit_guards::<1>(&runs[..1], pitch) || !unit_guards::<2>(&runs[43..], pitch) {
        return None;
    }
    Some((omni_pair(&runs[1..22], pitch, true)?, omni_pair(&runs[22..43], pitch, false)?))
}

/// Observe one of the two rows shared by Stacked and Stacked Omnidirectional.
/// The top row's dark extent starts one module in; the bottom starts at the edge.
pub(super) fn omni_half(runs: &[f64], top: bool) -> Option<OmniHalf> {
    if top {
        if runs.len() != 23 {
            return None;
        }
        let pitch = row_pitch(runs, 48);
        if !unit_guards::<1>(&runs[..1], pitch) || !unit_guards::<1>(&runs[22..], pitch) {
            return None;
        }
        omni_pair(&runs[1..22], pitch, true)
    } else {
        if runs.len() != 25 {
            return None;
        }
        let pitch = row_pitch(runs, 50);
        if !unit_guards::<2>(&runs[..2], pitch) || !unit_guards::<2>(&runs[23..], pitch) {
            return None;
        }
        omni_pair(&runs[2..23], pitch, false)
    }
}

/// Check both pairs together; physical row association remains the caller's job.
pub(super) fn combine(top: OmniHalf, bottom: OmniHalf) -> Option<FixedPrimary> {
    if !top.left || bottom.left || top.pitch.min(bottom.pitch) < top.pitch.max(bottom.pitch) * 0.8
    {
        return None;
    }
    let finders = 9 * u32::from(top.finder) + u32::from(bottom.finder);
    if matches!(finders, 8 | 72) {
        return None;
    }
    let expected = finders - u32::from(finders > 8) - u32::from(finders > 72);
    if (top.check + bottom.check) % 79 != expected {
        return None;
    }
    let value = u64::from(top.pair) * OMNI_RADIX + u64::from(bottom.pair);
    fixed_primary(value, OMNI_LINKAGE, OMNI_LINKAGE)
}

fn omni_pair(runs: &[f64], pitch: f64, left: bool) -> Option<OmniHalf> {
    let mut finder = modules::<5>(&runs[8..13], 15, pitch)?;
    if !left {
        finder.reverse();
    }
    let finder = OMNI_FINDERS.iter().position(|pattern| *pattern == finder)? as u8;

    // Rank and weight in character order, not in physical left-to-right order.
    let front = &runs[..8];
    let back = &runs[13..];
    let mut outside = modules::<8>(if left { front } else { back }, 16, pitch)?;
    let mut inside = modules::<8>(if left { back } else { front }, 15, pitch)?;
    if left {
        inside.reverse();
    } else {
        outside.reverse();
    }
    let outside_value = character::<4>(&outside, &OMNI_OUTSIDE, OMNI_OUTSIDE_END, false)?;
    let inside_value = character::<4>(&inside, &OMNI_INSIDE, OMNI_INSIDE_END, true)?;
    let weights = &OMNI_WEIGHTS[usize::from(!left)];
    Some(OmniHalf {
        pitch,
        finder,
        left,
        pair: outside_value * OMNI_INSIDE_END + inside_value,
        check: weighted(&outside, &weights[0]) + weighted(&inside, &weights[1]),
    })
}

pub(super) fn limited(runs: &[f64]) -> Option<FixedPrimary> {
    let (left, check, right) = limited_patterns(runs)?;
    let checksum = weighted(&left, &LIMITED_WEIGHTS[0]) + weighted(&right, &LIMITED_WEIGHTS[1]);
    if check != LIMITED_CHECKS[(checksum % 89) as usize] {
        return None;
    }
    let left_value = character::<7>(&left, &LIMITED_GROUPS, LIMITED_RADIX, false)?;
    let right_value = character::<7>(&right, &LIMITED_GROUPS, LIMITED_RADIX, false)?;
    let value = u64::from(left_value) * u64::from(LIMITED_RADIX) + u64::from(right_value);
    fixed_primary(value, LIMITED_LINKAGE, LIMITED_GTIN_END)
}

pub(super) fn limited_structure(runs: &[f64]) -> Option<()> {
    let (left, check, right) = limited_patterns(runs)?;
    if !LIMITED_CHECKS.contains(&check) {
        return None;
    }
    character::<7>(&left, &LIMITED_GROUPS, LIMITED_RADIX, false)?;
    character::<7>(&right, &LIMITED_GROUPS, LIMITED_RADIX, false)?;
    Some(())
}

fn limited_patterns(runs: &[f64]) -> Option<([u8; 14], [u8; 14], [u8; 14])> {
    if runs.len() != 45 {
        return None;
    }
    // Neither the leading light guard nor the trailing light margin is sampled.
    let pitch = row_pitch(runs, 73);
    if !unit_guards::<1>(&runs[..1], pitch) || !unit_guards::<2>(&runs[43..], pitch) {
        return None;
    }
    let left = modules::<14>(&runs[1..15], 26, pitch)?;
    let check = modules::<14>(&runs[15..29], 18, pitch)?;
    let right = modules::<14>(&runs[29..43], 26, pitch)?;
    Some((left, check, right))
}

fn character<const N: usize>(
    widths: &[u8],
    groups: &[Group],
    end: u32,
    odd_is_minor: bool,
) -> Option<u32> {
    let odd = core::array::from_fn::<_, N, _>(|i| widths[2 * i]);
    let even = core::array::from_fn::<_, N, _>(|i| widths[2 * i + 1]);
    // Each character already has its prescribed total; the odd sum selects
    // the group (and therefore fixes the even sum and both parities).
    let odd_sum = odd.iter().sum::<u8>();
    let index = groups.iter().position(|group| group.odd_modules == odd_sum)?;
    let group = groups[index];
    let odd = rank(&odd, group.odd_max, odd_is_minor)?;
    let even = rank(&even, group.even_max, !odd_is_minor)?;
    let (major, minor) = if odd_is_minor { (even, odd) } else { (odd, even) };
    let value = group.offset + major * group.stride + minor;
    let upper = groups.get(index + 1).map_or(end, |group| group.offset);
    (minor < group.stride && value < upper).then_some(value)
}

fn weighted(widths: &[u8], weights: &[u8]) -> u32 {
    widths
        .iter()
        .zip(weights)
        .map(|(&width, &weight)| u32::from(width) * u32::from(weight))
        .sum()
}

fn row_pitch(runs: &[f64], total: u8) -> f64 {
    runs.iter().sum::<f64>() / f64::from(total)
}

fn unit_guards<const N: usize>(runs: &[f64], pitch: f64) -> bool {
    modules::<N>(runs, N as u8, pitch) == Some([1; N])
}

fn fixed_primary(value: u64, linkage: u64, gtin_end: u64) -> Option<FixedPrimary> {
    let linked = value >= linkage;
    let digits = if linked { value - linkage } else { value };
    if digits >= gtin_end {
        return None;
    }
    Some(FixedPrimary {
        text: gtin(digits)?,
        linked,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    // Dark-to-dark runs obtained from the pinned independent writer. The same
    // 01234567890128 input produces OMNI for both tall and truncated prints.
    const OMNI: [u8; 45] = [
        1, 1, 1, 3, 1, 3, 1, 5, 1, 1, 3, 9, 1, 1, 3, 1, 3, 2, 3, 1, 1, 1, 1, 2, 2, 1, 3, 1,
        3, 2, 1, 1, 7, 3, 3, 3, 2, 1, 1, 2, 2, 2, 3, 1, 1,
    ];
    const OMNI_LINKED: [u8; 45] = [
        1, 1, 2, 1, 1, 1, 4, 1, 5, 2, 7, 4, 1, 1, 2, 1, 4, 2, 1, 3, 1, 1, 1, 2, 2, 1, 3, 2,
        3, 1, 1, 1, 9, 3, 1, 2, 2, 2, 2, 3, 3, 1, 1, 1, 1,
    ];
    const STACKED_TOP: [u8; 23] = [1, 1, 1, 3, 1, 3, 1, 5, 1, 1, 3, 9, 1, 1, 3, 1, 3, 2, 3, 1, 1, 1, 1];
    const STACKED_BOTTOM: [u8; 25] = [
        1, 1, 1, 2, 2, 1, 3, 1, 3, 2, 1, 1, 7, 3, 3, 3, 2, 1, 1, 2, 2, 2, 3, 1, 1,
    ];
    const STACKED_OMNI_LINKED_TOP: [u8; 23] = [
        1, 1, 2, 1, 1, 1, 4, 1, 5, 2, 7, 4, 1, 1, 2, 1, 4, 2, 1, 3, 1, 1, 1,
    ];
    const STACKED_OMNI_LINKED_BOTTOM: [u8; 25] = [
        1, 1, 1, 2, 2, 1, 3, 2, 3, 1, 1, 1, 9, 3, 1, 2, 2, 2, 2, 3, 3, 1, 1, 1, 1,
    ];
    const LIMITED_CC_A_EXAMPLE: [u8; 45] = [
        1, 1, 3, 2, 5, 1, 1, 1, 1, 1, 2, 2, 2, 3, 1, 1, 1, 1, 1, 2, 1, 1, 1, 1, 2, 2, 2, 1,
        1, 1, 1, 4, 3, 1, 1, 2, 2, 2, 1, 1, 2, 4, 1, 1, 1,
    ];
    const LIMITED_ZERO: [u8; 45] = [
        1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 6, 1, 6, 3, 1, 1, 1, 3, 1, 1, 1, 1, 2, 1, 2, 1, 1,
        1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 6, 1, 6, 3, 1, 1,
    ];
    const LIMITED_LINKED_MAX: [u8; 45] = [
        1, 4, 1, 6, 1, 1, 1, 1, 1, 1, 1, 5, 1, 1, 1, 1, 2, 1, 1, 1, 2, 1, 1, 2, 1, 2, 1, 1,
        1, 1, 1, 4, 1, 1, 3, 3, 2, 1, 1, 1, 4, 2, 1, 1, 1,
    ];

    fn measured<const N: usize>(widths: [u8; N], pitch: f64) -> [f64; N] {
        core::array::from_fn(|i| f64::from(widths[i]) * pitch + [-0.11, 0.14, -0.03][i % 3])
    }

    fn expect(primary: Option<FixedPrimary>, text: &[u8; 16], linked: bool) {
        assert_eq!(primary, Some(FixedPrimary { text: *text, linked }));
    }

    #[test]
    fn databar_fixed_full_rows() {
        expect(omni(&measured(OMNI, 2.7)), b"0101234567890128", false);
        expect(omni(&OMNI_LINKED.map(f64::from)), b"0199999999999997", true);
        expect(limited(&LIMITED_ZERO.map(f64::from)), b"0100000000000000", false);
        expect(limited(&measured(LIMITED_CC_A_EXAMPLE, 3.2)), b"0113112345678906", true);
        expect(limited(&LIMITED_LINKED_MAX.map(f64::from)), b"0119999999999991", true);
    }

    #[test]
    fn databar_fixed_stacked_pairs() {
        let top = omni_half(&measured(STACKED_TOP, 3.0), true).unwrap();
        let bottom = omni_half(&measured(STACKED_BOTTOM, 3.2), false).unwrap();
        assert_eq!((top.finder, bottom.finder), (8, 2));
        assert!((top.pitch - 3.0).abs() < 0.01);
        expect(combine(top, bottom), b"0101234567890128", false);
        assert!(combine(top, top).is_none());
        assert!(combine(bottom, top).is_none());
        let other_pitch = omni_half(&measured(STACKED_BOTTOM, 5.0), false).unwrap();
        assert!(combine(top, other_pitch).is_none());
        assert!(omni_half(&STACKED_TOP.map(f64::from), false).is_none());
        assert!(omni_half(&STACKED_BOTTOM.map(f64::from), true).is_none());

        let top = omni_half(&STACKED_OMNI_LINKED_TOP.map(f64::from), true).unwrap();
        let bottom = omni_half(&STACKED_OMNI_LINKED_BOTTOM.map(f64::from), false).unwrap();
        expect(combine(top, bottom), b"0199999999999997", true);
    }

    #[test]
    fn databar_fixed_rejects_wrong_checks_and_guards() {
        let mut full = OMNI;
        full[9..14].copy_from_slice(&[3, 5, 5, 1, 1]);
        assert!(omni(&full.map(f64::from)).is_none());
        let mut top = STACKED_TOP;
        top[9..14].copy_from_slice(&[3, 5, 5, 1, 1]);
        let top = omni_half(&top.map(f64::from), true).unwrap();
        let bottom = omni_half(&STACKED_BOTTOM.map(f64::from), false).unwrap();
        assert!(combine(top, bottom).is_none());

        let mut full = LIMITED_CC_A_EXAMPLE;
        full[15..29].copy_from_slice(&[1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 3, 3, 1, 1]);
        assert!(limited(&full.map(f64::from)).is_none());
        let mut full = OMNI;
        full[0] = 2;
        assert!(omni(&full.map(f64::from)).is_none());
    }

    #[test]
    fn databar_fixed_rejects_reserved_values() {
        // Checksummed combinations of writer characters: Omni's first unused
        // linked value, Limited's first gap value and first unused linked value.
        let omni_high: [u8; 45] = [
            1, 1, 2, 1, 1, 1, 4, 1, 5, 2, 5, 6, 1, 1, 2, 1, 4, 2, 1, 3, 1, 1, 1, 2, 2, 1, 4,
            2, 2, 1, 1, 1, 7, 3, 3, 2, 2, 2, 2, 3, 3, 1, 1, 1, 1,
        ];
        let limited_gap: [u8; 45] = [
            1, 2, 4, 2, 2, 1, 2, 1, 1, 1, 2, 1, 5, 1, 1, 2, 1, 1, 1, 1, 1, 1, 3, 1, 1, 2, 1,
            1, 1, 1, 1, 4, 1, 1, 3, 3, 2, 1, 2, 1, 1, 2, 3, 1, 1,
        ];
        let limited_high: [u8; 45] = [
            1, 4, 1, 6, 1, 1, 1, 1, 1, 1, 1, 5, 1, 1, 1, 1, 1, 1, 1, 1, 2, 1, 1, 2, 1, 2, 2,
            1, 1, 1, 1, 4, 1, 1, 3, 3, 2, 1, 2, 1, 1, 2, 3, 1, 1,
        ];
        assert!(omni(&omni_high.map(f64::from)).is_none());
        assert!(limited(&limited_gap.map(f64::from)).is_none());
        assert!(limited(&limited_high.map(f64::from)).is_none());

        let mut full = OMNI;
        full[9..14].copy_from_slice(&[3, 8, 2, 1, 1]);
        full[30..35].copy_from_slice(&[1, 1, 9, 3, 1]);
        assert!(omni(&full.map(f64::from)).is_none()); // Reserved finder pair (0, 8).
        full[9..14].copy_from_slice(&[1, 3, 9, 1, 1]);
        full[30..35].copy_from_slice(&[1, 1, 2, 8, 3]);
        assert!(omni(&full.map(f64::from)).is_none()); // Reserved finder pair (8, 0).
    }
}
