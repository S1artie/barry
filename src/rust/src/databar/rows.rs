// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

//! Physical primary rows in a single fitted coordinate system. Separator
//! samples are independent source evidence; decoded data cannot fill one in.

use super::{expanded, fixed, modules, payload::ExpandedPayload};
use crate::clock::perf_counter;
use expanded::{Block, MAX_BLOCKS};

pub(super) use super::metadata::DataBarLayout;

pub(super) enum PrimaryMessage {
    Fixed(fixed::FixedPrimary),
    Expanded(ExpandedPayload),
}

impl PrimaryMessage {
    pub(super) fn text(&self) -> &[u8] {
        match self {
            Self::Fixed(fixed) => &fixed.text,
            Self::Expanded(expanded) => expanded.bytes(),
        }
    }

    pub(super) fn linked(&self) -> bool {
        match self {
            Self::Fixed(fixed) => fixed.linked,
            Self::Expanded(expanded) => expanded.linked,
        }
    }
}

pub(super) struct Assembly {
    pub(super) layout: DataBarLayout,
    pub(super) rows: u8,
    pub(super) votes: u8,
    pub(super) scanlines: u8,
    pub(super) message: PrimaryMessage,
}

/// Measured from first to last dark edge. `y` is the midpoint projected in
/// the common primary coordinate system. `reverse` is acquisition direction,
/// not the alternating physical order used by Expanded Stacked.
#[derive(Clone, Copy)]
pub(super) struct Profile<'a> {
    pub(super) y: f64,
    pub(super) runs: &'a [f64],
    pub(super) reverse: bool,
}

pub(super) struct Row<'a> {
    pub(super) left: f64,
    pub(super) top: f64,
    pub(super) bottom: f64,
    pub(super) pitch: f64,
    pub(super) slope: f64,
    /// Original-pixel module centres, including the row's two outer guards;
    /// 0 light, 1 dark, 2 unavailable. No outer quiet margin.
    pub(super) bits: &'a [u8],
    pub(super) profiles: &'a [Profile<'a>],
}

/// Observed separator rows in physical top-to-bottom order; each is indexed
/// from the same left edge as the primary, with short tails represented by light.
/// An empty bank is an unresolved separator, never proof of a join.
pub(super) struct Gap<'a> {
    pub(super) strips: &'a [&'a [u8]],
    /// Whether actual vertical samples establish uninterrupted local support
    /// even if one of the two fixed-layout separator patterns cannot be resolved.
    pub(super) contact: bool,
}

const MAX_RUNS: usize = MAX_BLOCKS * 21 + 4;
const MAX_PROFILES: usize = 21;

fn forward<'a>(profile: &'a Profile<'_>, scratch: &'a mut [f64; MAX_RUNS]) -> Option<&'a [f64]> {
    if profile.reverse {
        let scratch = scratch.get_mut(..profile.runs.len())?;
        for (dst, &src) in scratch.iter_mut().zip(profile.runs.iter().rev()) {
            *dst = src;
        }
        Some(scratch)
    } else {
        Some(profile.runs)
    }
}

fn shape_valid(rows: &[Row<'_>], gaps: &[Gap<'_>]) -> Option<usize> {
    if !(2..=MAX_BLOCKS).contains(&rows.len()) || gaps.len() + 1 != rows.len() {
        return None;
    }
    let first = &rows[0];
    let mut profiles = MAX_PROFILES;
    for (r, row) in rows.iter().enumerate() {
        if ![row.left, row.top, row.bottom, row.pitch, row.slope].iter().all(|x| x.is_finite())
            || row.pitch <= 0.0
            || row.bottom <= row.top
            || (row.left - first.left).abs() > 2.5 * first.pitch
            || !(0.8..=1.25).contains(&(row.pitch / first.pitch))
            || (row.slope - first.slope).abs() > 0.15
            || row.profiles.len() > MAX_PROFILES
        {
            return None;
        }
        if r > 0 {
            let distance = row.top - rows[r - 1].bottom;
            if !(0.20..=5.0).contains(&(distance / row.pitch)) || !gaps[r - 1].contact {
                return None;
            }
        }
        let mut previous = None;
        for profile in row.profiles {
            if !(row.top < profile.y && profile.y < row.bottom)
                || previous.is_some_and(|y| profile.y - y < 0.5 * row.pitch)
            {
                return None;
            }
            previous = Some(profile.y);
        }
        profiles = profiles.min(row.profiles.len());
    }
    (profiles >= 2).then_some(profiles)
}

fn matches_strip(strip: &[u8], width: usize, mut expected: impl FnMut(usize) -> Option<u8>) -> bool {
    if strip.len() < width {
        return false;
    }
    let (mut expected_count, mut observed_count, mut errors, mut dark) = (0, 0, 0, 0);
    for (i, &observed) in strip[..width].iter().enumerate() {
        let Some(bit) = expected(i) else { continue };
        expected_count += 1;
        if observed <= 1 {
            observed_count += 1;
            errors += usize::from(observed != bit);
            dark += usize::from(observed == 1);
        }
    }
    expected_count > 0 && 5 * observed_count >= 4 * expected_count
        && dark >= 4 && errors * 12 <= observed_count
}

fn stacked_single(above: &[u8], below: &[u8], strip: &[u8]) -> bool {
    // ISO 24724 §5.3.2.1: invert agreement; use a dark module after light
    // for disagreements. The writer leaves the margins clear.
    let mut bit = 0;
    matches_strip(strip, 50, |i| {
        if !(1..46).contains(&i) {
            return Some(0);
        }
        let (a, b) = (above[i], below[i]);
        bit = match (a, b, bit) {
            (0, 0, _) => 1,
            (1, 1, _) => 0,
            (0 | 1, 0 | 1, 0 | 1) => 1 - bit,
            _ => 2,
        };
        if i < 4 { Some(0) } else { (bit <= 1).then_some(bit) }
    })
}

fn inverted_strip(row: &[u8], strip: &[u8], width: usize, skip: impl Fn(usize) -> bool) -> bool {
    matches_strip(strip, width, |i| {
        if i < 4 || i + 4 >= row.len() {
            Some(0)
        } else if skip(i) || row[i] > 1 {
            None
        } else {
            Some(1 - row[i])
        }
    })
}

fn middle_strip(strip: &[u8], width: usize, end: usize) -> bool {
    matches_strip(strip, width, |i| Some(u8::from((5..end).contains(&i) && i & 1 == 1)))
}

fn fixed_layout(rows: &[Row<'_>], gap: &Gap<'_>) -> Option<DataBarLayout> {
    use DataBarLayout::{Stacked, StackedOmnidirectional, StackedUnspecified};
    let (top, bottom) = (rows[0].bits, rows[1].bits);
    if top.len() != 50 || bottom.len() != 50 {
        return None;
    }
    match gap.strips {
        [middle] if stacked_single(top, bottom, middle) => Some(Stacked),
        [upper, middle, lower] if middle_strip(middle, 50, 46)
            && inverted_strip(top, upper, 50, |i| (18..31).contains(&i))
            && inverted_strip(bottom, lower, 50, |i| (19..32).contains(&i)) =>
        {
            Some(StackedOmnidirectional)
        }
        // Contradictory, fully observed patterns are not an unknown layout.
        strips if strips.is_empty() || strips.iter().all(|row| {
            row.iter().filter(|&&bit| bit > 1).count() * 5 > row.len()
        }) => Some(StackedUnspecified),
        _ => None,
    }
}

#[derive(Clone, Copy)]
struct ExpandedRow {
    blocks: usize,
    short: bool,
    special: bool,
    rtl: bool,
    first_dark: bool,
}

impl ExpandedRow {
    fn width(self) -> usize {
        49 * self.blocks + 4 + usize::from(self.special) - 17 * usize::from(self.short)
    }

    fn measure(self, runs: &[f64], pitch: f64, out: &mut [Block], scratch: &mut [f64; MAX_RUNS]) -> Option<()> {
        let inside = 21 * self.blocks - 8 * usize::from(self.short);
        let guards_left = if self.first_dark { 2 } else { 1 };
        let guards_right = if self.first_dark == (inside & 1 == 1) { 2 } else { 1 };
        if runs.len() != guards_left + inside + guards_right {
            return None;
        }
        for edge in [&runs[..guards_left], &runs[runs.len() - guards_right..]] {
            let valid = if edge.len() == 1 {
                modules::<1>(edge, 1, pitch).is_some()
            } else {
                modules::<2>(edge, 2, pitch).is_some()
            };
            if !valid {
                return None;
            }
        }
        let inner = &runs[guards_left..guards_left + inside];
        let inner = if self.rtl {
            for (dst, &src) in scratch[..inside].iter_mut().zip(inner.iter().rev()) {
                *dst = src;
            }
            &scratch[..inside]
        } else {
            inner
        };
        expanded::measure_blocks(inner, pitch, out)
    }

    fn in_finder(self, module: usize) -> bool {
        // Ignore the complete 15-module finder in the inversion check.
        // A reversed left-only last block puts the finder at its front.
        let start = 2 + usize::from(self.special) + if self.rtl && self.short { 0 } else { 17 };
        module >= start && (module - start) % 49 < 15
    }
}

fn expanded_layout(rows: &[Row<'_>], gaps: &[Gap<'_>], layout: &mut [ExpandedRow; MAX_BLOCKS]) -> Option<usize> {
    let nominal = rows[0].bits.len().checked_sub(4)?;
    if nominal % 49 != 0 {
        return None;
    }
    let columns = nominal / 49;
    if !(1..MAX_BLOCKS).contains(&columns) {
        return None;
    }
    let mut blocks = 0;
    for (i, (row, spec)) in rows.iter().zip(layout.iter_mut()).enumerate() {
        let last = i + 1 == rows.len();
        let even_row = i & 1 == 1;
        let mut found = None;
        for n in 1..=columns {
            if !last && n != columns {
                continue;
            }
            let special = last && even_row && n < columns && columns % 2 == 0 && n % 2 == 1;
            for short in [false, true] {
                if short && (!last || n == 1) {
                    continue;
                }
                let candidate = ExpandedRow {
                    blocks: n, short, special,
                    rtl: even_row && columns % 2 == 0 && !special,
                    first_dark: even_row && !special,
                };
                if row.bits.len() == candidate.width() {
                    if found.replace(candidate).is_some() {
                        return None;
                    }
                }
            }
        }
        *spec = found?;
        blocks += spec.blocks;
    }
    if !(2..=MAX_BLOCKS).contains(&blocks) {
        return None;
    }
    for (i, gap) in gaps.iter().enumerate() {
        let [upper, middle, lower] = gap.strips else { return None };
        let t = layout[i];
        let b = layout[i + 1];
        if !middle_strip(middle, nominal + 4, nominal)
            || !inverted_strip(rows[i].bits, upper, nominal + 4, |module| t.in_finder(module))
            || !inverted_strip(rows[i + 1].bits, lower, nominal + 4, |module| b.in_finder(module))
        {
            return None;
        }
    }
    Some(columns)
}

/// Classify a measured assembly without opening its payload or requiring
/// independent decoding profiles. The fitter supplies only physically
/// contiguous rows to this structural separator check.
pub(super) fn structural_layout(rows: &[Row<'_>], gaps: &[Gap<'_>]) -> Option<DataBarLayout> {
    if !(2..=MAX_BLOCKS).contains(&rows.len()) || gaps.len() + 1 != rows.len()
        || gaps.iter().any(|gap| !gap.contact)
    {
        return None;
    }
    if rows.len() == 2 && rows[0].bits.len() == 50 && rows[1].bits.len() == 50 {
        return fixed_layout(rows, &gaps[0]);
    }
    let mut layout = [ExpandedRow {
        blocks: 0, short: false, special: false, rtl: false, first_dark: false,
    }; MAX_BLOCKS];
    expanded_layout(rows, gaps, &mut layout).map(|_| DataBarLayout::ExpandedStacked)
}

pub(super) fn consensus(
    layout: DataBarLayout, row_count: usize, scanlines: usize, deadline: f64,
    mut decode: impl FnMut(usize) -> Option<PrimaryMessage>,
) -> Option<Assembly> {
    let mut first: Option<PrimaryMessage> = None;
    let mut votes = 0;
    for i in 0..scanlines {
        if perf_counter() >= deadline {
            return None;
        }
        let Some(message) = decode(i) else { continue };
        if let Some(existing) = &first {
            if existing.linked() != message.linked() || existing.text() != message.text() {
                return None;
            }
        } else {
            first = Some(message);
        }
        votes += 1;
    }
    if votes < 2 || perf_counter() >= deadline {
        return None;
    }
    Some(Assembly { layout, rows: row_count as u8, votes, scanlines: scanlines as u8, message: first? })
}

/// At most one assembly may pass, with >=2 independently measured complete
/// profile sets. The caller presents the physical data rows in top-to-bottom
/// order from one bounded candidate, not Cartesian products of nearby rows.
pub(super) fn assemble(rows: &[Row<'_>], gaps: &[Gap<'_>], deadline: f64) -> Option<Assembly> {
    if perf_counter() >= deadline {
        return None;
    }
    let scans = shape_valid(rows, gaps)?;
    let mut reversed = [0.0; MAX_RUNS];
    if rows.len() == 2 && rows[0].bits.len() == 50 && rows[1].bits.len() == 50 {
        let layout = fixed_layout(rows, &gaps[0])?;
        return consensus(layout, rows.len(), scans, deadline, |i| {
            let top = fixed::omni_half(forward(&rows[0].profiles[i], &mut reversed)?, true)?;
            let bottom = fixed::omni_half(forward(&rows[1].profiles[i], &mut reversed)?, false)?;
            Some(PrimaryMessage::Fixed(fixed::combine(top, bottom)?))
        });
    }
    let mut row_specs = [ExpandedRow { blocks: 0, short: false, special: false, rtl: false, first_dark: false }; MAX_BLOCKS];
    let columns = expanded_layout(rows, gaps, &mut row_specs)?;
    let mut reorder = [0.0; MAX_RUNS];
    consensus(DataBarLayout::ExpandedStacked, rows.len(), scans, deadline, |i| {
        let mut blocks = [Block::EMPTY; MAX_BLOCKS];
        let mut offset = 0;
        for (row, &spec) in rows.iter().zip(&row_specs) {
            if perf_counter() >= deadline {
                return None;
            }
            let runs = forward(&row.profiles[i], &mut reversed)?;
            spec.measure(runs, row.pitch, &mut blocks[offset..offset + spec.blocks], &mut reorder)?;
            offset += spec.blocks;
        }
        let message = expanded::decode_blocks(&blocks[..offset])?;
        if message.linked && columns < 2 {
            return None;
        }
        Some(PrimaryMessage::Expanded(message))
    })
}

#[cfg(test)]
mod tests;
