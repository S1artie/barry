// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

//! Invert the physical DotCode lattice before interpreting any message words.

use super::{data_words, Record, MAX_DATA_WORDS, UNKNOWN};
use crate::prime_rs::{expired, CorrectionError, CorrectionScratch};

const FIELD_SIZE: u16 = 113;
const BLOCK_WORDS: usize = FIELD_SIZE as usize - 1;
const MAX_CHECKS: usize = 39;
const MAX_STRIDE: usize = 20;
const MAX_WORDS: usize = 1 + MAX_DATA_WORDS + 3 + MAX_DATA_WORDS / 2;
const ERASED: u8 = FIELD_SIZE as u8;
const RESERVED: usize = 6;
const WORD_BITS: usize = 9;
const FULL_WORD: u16 = (1 << WORD_BITS) - 1;
const MASK_INCREMENTS: [u16; 4] = [0, 3, 7, 17];

type Field = CorrectionScratch<FIELD_SIZE, 3, BLOCK_WORDS, MAX_CHECKS, { MAX_CHECKS + 1 }>;

const _: () = {
    assert!(MAX_WORDS.div_ceil(BLOCK_WORDS) == MAX_STRIDE);
    // For d data words and c checks, n = 1 + d + c = 3c - 4 or 3c - 5.
    // Since n <= 112s, c <= (112s + 5)/3 and ceil(c/s) <= 39 for every stride s.
    assert!(MAX_CHECKS == (BLOCK_WORDS + 5) / 3);
};

// Annex C character patterns transcribed from pinned Zint 2.15.0; the fold and
// corner facts come from the same source. See NOTICE-DotCode for BSD-3-Clause attribution.
const PATTERNS: [u16; FIELD_SIZE as usize] = [
    0x155, 0x0ab, 0x0ad, 0x0b5, 0x0d5, 0x156, 0x15a, 0x16a, 0x1aa, 0x0ae,
    0x0b6, 0x0ba, 0x0d6, 0x0da, 0x0ea, 0x12b, 0x12d, 0x135, 0x14b, 0x14d,
    0x153, 0x159, 0x165, 0x169, 0x195, 0x1a5, 0x1a9, 0x057, 0x05b, 0x05d,
    0x06b, 0x06d, 0x075, 0x097, 0x09b, 0x09d, 0x0a7, 0x0b3, 0x0b9, 0x0cb,
    0x0cd, 0x0d3, 0x0d9, 0x0e5, 0x0e9, 0x12e, 0x136, 0x13a, 0x14e, 0x15c,
    0x166, 0x16c, 0x172, 0x174, 0x196, 0x19a, 0x1a6, 0x1ac, 0x1b2, 0x1b4,
    0x1ca, 0x1d2, 0x1d4, 0x05e, 0x06e, 0x076, 0x07a, 0x09e, 0x0bc, 0x0ce,
    0x0dc, 0x0e6, 0x0ec, 0x0f2, 0x0f4, 0x117, 0x11b, 0x11d, 0x127, 0x133,
    0x139, 0x147, 0x163, 0x171, 0x18b, 0x18d, 0x193, 0x199, 0x1a3, 0x1b1,
    0x1c5, 0x1c9, 0x1d1, 0x02f, 0x037, 0x03b, 0x03d, 0x04f, 0x067, 0x073,
    0x079, 0x08f, 0x0c7, 0x0e3, 0x0f1, 0x11e, 0x13c, 0x178, 0x18e, 0x19c,
    0x1b8, 0x1c6, 0x1cc,
];

const INVERSE: [u8; 1 << WORD_BITS] = {
    let mut inverse = [ERASED; 1 << WORD_BITS];
    let mut word = 0;
    while word < PATTERNS.len() {
        let bits = PATTERNS[word];
        assert!(bits <= FULL_WORD && bits.count_ones() == 5 && inverse[bits as usize] == ERASED);
        inverse[bits as usize] = word as u8;
        word += 1;
    }
    inverse
};

#[derive(Clone, Copy)]
struct Layout {
    rows: u16,
    columns: u16,
    systematic: usize,
    total: usize,
    stride: usize,
    fill: usize,
}

impl Layout {
    fn new(rows: usize, columns: usize) -> Option<Self> {
        let rows16 = u16::try_from(rows).ok()?;
        let columns16 = u16::try_from(columns).ok()?;
        let data = data_words(rows16, columns16)?;
        let systematic = 1 + data; // The 2-bit mask participates as word zero.
        let total = systematic + 3 + data / 2;
        let stride = total.div_ceil(BLOCK_WORDS);
        let fill = (rows * columns / 2).checked_sub(2 + WORD_BITS * (total - 1))?;
        (data <= MAX_DATA_WORDS && stride <= MAX_STRIDE && stride <= systematic).then_some(Self {
            rows: rows16,
            columns: columns16,
            systematic,
            total,
            stride,
            fill,
        })
    }
}

/// Both traversals start with even module parity. The ordinary positions are
/// followed by the six reserved positions, in their different fold orders.
struct Fold {
    major: usize,
    minor: usize,
    major_len: usize,
    minor_len: usize,
    vertical: bool,
    corners: [(usize, usize); RESERVED],
}

impl Fold {
    fn new(rows: usize, columns: usize) -> Self {
        let vertical = rows % 2 == 0;
        let (major_len, minor_len, corners) = if vertical {
            (columns, rows, [
                (rows - 2, columns - 1), (rows - 2, 0), (rows - 1, columns - 2),
                (rows - 1, 1), (0, columns - 1), (0, 0),
            ])
        } else {
            (rows, columns, [
                (0, columns - 2), (rows - 1, columns - 2), (1, columns - 1),
                (rows - 2, columns - 1), (0, 0), (rows - 1, 0),
            ])
        };
        Self { major: 0, minor: 0, major_len, minor_len, vertical, corners }
    }
}

impl Iterator for Fold {
    type Item = (usize, usize);

    fn next(&mut self) -> Option<Self::Item> {
        while self.major < self.major_len {
            if self.minor >= self.minor_len {
                self.major += 1;
                self.minor = self.major & 1;
                continue;
            }
            let site = if self.vertical {
                (self.minor, self.major)
            } else {
                (self.major_len - 1 - self.major, self.minor)
            };
            self.minor += 2;
            if !self.corners.contains(&site) {
                return Some(site);
            }
        }
        let result = self.corners.get(self.major - self.major_len).copied()?;
        self.major += 1;
        Some(result)
    }
}

#[derive(Clone, Copy, Default)]
struct Observation {
    dots: u16,
    known: u16,
}

impl Observation {
    fn read(fold: &mut Fold, width: usize, sample: &mut impl FnMut(usize, usize) -> u8) -> Option<Self> {
        let mut observation = Self::default();
        for _ in 0..width {
            let (row, column) = fold.next()?;
            observation.dots <<= 1;
            observation.known <<= 1;
            match sample(row, column) {
                bit @ (0 | 1) => {
                    observation.dots |= u16::from(bit);
                    observation.known |= 1;
                }
                UNKNOWN => {}
                _ => return None,
            }
        }
        Some(observation)
    }
}

struct GridScratch {
    received: [u8; MAX_WORDS],
    last: Observation,
    corrected_mask: u16,
    masked: [u16; MAX_DATA_WORDS],
    unmasked: [u16; MAX_DATA_WORDS],
    block: [u16; BLOCK_WORDS],
    erasures: [u16; MAX_CHECKS],
}

struct BlockEvidence {
    corrected: u16,
    changed_data: bool,
    // Count the ignored final word here even when priming contributes no
    // reported correction. It still costs an equation in the field solve.
    has_non_erasure_check: bool,
}

impl GridScratch {
    fn read(
        &mut self,
        layout: Layout,
        mut sample: impl FnMut(usize, usize) -> u8,
        deadline: f64,
    ) -> Option<u16> {
        let mut fold = Fold::new(usize::from(layout.rows), usize::from(layout.columns));
        let mask = Observation::read(&mut fold, 2, &mut sample)?;
        self.received[0] = if mask.known == 3 { mask.dots as u8 } else { ERASED };
        for index in 1..layout.total {
            if index % 16 == 0 && expired(deadline) {
                return None;
            }
            let word = Observation::read(&mut fold, WORD_BITS, &mut sample)?;
            self.received[index] = if word.known == FULL_WORD { INVERSE[word.dots as usize] } else { ERASED };
            self.last = word;
        }
        for _ in 0..layout.fill {
            let (row, column) = fold.next()?;
            // Fill is not part of the RS stream. Unknown stays unknown, but a
            // known zero is incompatible with the required all-one fill.
            if !matches!(sample(row, column), 1 | UNKNOWN) {
                return None;
            }
        }
        debug_assert!(fold.next().is_none());
        // Reserved sites are consecutive at the tail. If fill uses fewer than
        // six of them, the rest occur entirely in the final check word.
        let reserved_bits = (1 << RESERVED.saturating_sub(layout.fill)) - 1;
        let observed_white = self.last.known & !self.last.dots;
        Some(if observed_white & reserved_bits == 0 { reserved_bits } else { 0 })
    }

    fn correct_block(
        &mut self,
        field: &mut Field,
        layout: Layout,
        start: usize,
        ignored_corners: u16,
        deadline: f64,
    ) -> Result<BlockEvidence, CorrectionError> {
        if expired(deadline) {
            return Err(CorrectionError::Deadline);
        }
        let count = (layout.total - start).div_ceil(layout.stride);
        let systematic = (layout.systematic - start).div_ceil(layout.stride);
        let checks = count - systematic;
        if count > BLOCK_WORDS || !(1..=MAX_CHECKS).contains(&checks) || checks >= count {
            return Err(CorrectionError::Invalid);
        }
        let last_index = layout.total - 1;
        let indices = (start..layout.total).step_by(layout.stride);
        let mut erased = 0;
        for (i, index) in indices.clone().enumerate() {
            let received = self.received[index];
            if received == ERASED || (ignored_corners != 0 && index == last_index) {
                if erased == checks {
                    return Err(CorrectionError::Uncorrectable);
                }
                self.erasures[erased] = i as u16;
                self.block[i] = 0;
                erased += 1;
            } else {
                self.block[i] = u16::from(received);
            }
        }
        field.correct(&mut self.block[..count], &self.erasures[..erased], checks, deadline)?;

        let mut corrected = 0;
        let mut changed_data = false;
        for (i, index) in indices.enumerate() {
            let word = self.block[i];
            if ignored_corners != 0 && index == last_index {
                corrected += self.primed_correction(word, ignored_corners)
                    .ok_or(CorrectionError::Uncorrectable)?;
            } else {
                // A recovered erasure counts even when its value turns out to
                // be zero; its placeholder was not a received field element.
                corrected += u16::from(word != u16::from(self.received[index]));
            }
            if index == 0 {
                changed_data |= self.corrected_mask != word;
                self.corrected_mask = word;
            } else if index < layout.systematic {
                changed_data |= self.masked[index - 1] != word;
                self.masked[index - 1] = word;
            }
        }
        Ok(BlockEvidence { corrected, changed_data, has_non_erasure_check: erased < checks })
    }

    fn primed_correction(&self, word: u16, ignored_corners: u16) -> Option<u16> {
        let non_corner = FULL_WORD ^ ignored_corners;
        let pattern = PATTERNS[word as usize];
        if (pattern ^ self.last.dots) & self.last.known & non_corner != 0 {
            return None;
        }
        // Reverse design-only changes without counting them. Unknown non-corner
        // bits still needed recovery, even in a word affected by both causes.
        Some(u16::from(!self.last.known & non_corner != 0))
    }

    fn parse(
        &mut self,
        layout: Layout,
        corrected: u16,
        record: &mut Record,
        deadline: f64,
    ) -> Result<(), CorrectionError> {
        let increment = *MASK_INCREMENTS.get(self.corrected_mask as usize).ok_or(CorrectionError::Invalid)?;
        let len = layout.systematic - 1;
        let mut weight = 0;
        for i in 0..len {
            if i % 128 == 0 && expired(deadline) {
                return Err(CorrectionError::Deadline);
            }
            self.unmasked[i] = Field::sub(self.masked[i], weight);
            weight = Field::add(weight, increment);
        }
        record.clear();
        let valid = record.payload.parse(&self.unmasked[..len], deadline);
        if expired(deadline) {
            return Err(CorrectionError::Deadline);
        }
        valid.ok_or(CorrectionError::Invalid)?;
        record.rows = layout.rows;
        record.columns = layout.columns;
        record.mask = self.corrected_mask as u8;
        record.corrected_codewords = corrected;
        Ok(())
    }
}

/// Retains just a word bank and reusable result storage, not a grid-sized image.
pub(crate) struct GridDecoder {
    field: Field,
    scratch: Box<GridScratch>,
    trial: Record,
    pub(crate) result: Record,
}

impl GridDecoder {
    pub(crate) fn new() -> Self {
        Self {
            field: Field::new(),
            scratch: Box::new(GridScratch {
                received: [ERASED; MAX_WORDS],
                last: Observation::default(),
                corrected_mask: 0,
                masked: [0; MAX_DATA_WORDS],
                unmasked: [0; MAX_DATA_WORDS],
                block: [0; BLOCK_WORDS],
                erasures: [0; MAX_CHECKS],
            }),
            trial: Record::new(),
            result: Record::new(),
        }
    }

    #[cfg(test)]
    pub(crate) fn decode(
        &mut self,
        rows: usize,
        columns: usize,
        sample: impl FnMut(usize, usize) -> u8,
        deadline: f64,
    ) -> Option<()> {
        self.decode_grid(rows, columns, sample, false, deadline)
    }

    /// Choosing a physical extent from pixels needs at least one check
    /// beyond those used to fill erasures, across all independent blocks.
    /// A full erasure interpolation is still valid at a known grid extent,
    /// but cannot distinguish competing dimensions in a source image.
    pub(crate) fn decode_extent(
        &mut self,
        rows: usize,
        columns: usize,
        sample: impl FnMut(usize, usize) -> u8,
        deadline: f64,
    ) -> Option<()> {
        self.decode_grid(rows, columns, sample, true, deadline)
    }

    fn decode_grid(
        &mut self,
        rows: usize,
        columns: usize,
        sample: impl FnMut(usize, usize) -> u8,
        require_extent_evidence: bool,
        deadline: f64,
    ) -> Option<()> {
        self.result.clear();
        if expired(deadline) {
            return None;
        }
        let layout = Layout::new(rows, columns)?;
        let corners = self.scratch.read(layout, sample, deadline)?;
        let result = self.resolve(layout, corners, require_extent_evidence, deadline);
        if result.is_none() {
            self.result.clear();
        }
        self.trial.clear();
        result
    }

    fn resolve(&mut self, layout: Layout, corners: u16, require_extent_evidence: bool,
               deadline: f64) -> Option<()> {
        let alternative = (corners != 0).then_some((layout.total - 1) % layout.stride);
        let mut common = 0;
        let mut common_evidence = !require_extent_evidence;
        for start in 0..layout.stride {
            if Some(start) != alternative {
                let block = self.scratch.correct_block(&mut self.field, layout, start, 0, deadline).ok()?;
                common += block.corrected;
                common_evidence |= block.has_non_erasure_check;
            }
        }
        let Some(start) = alternative else {
            if !common_evidence { return None; }
            return self.scratch.parse(layout, common, &mut self.result, deadline).ok();
        };
        // Only the block containing the final check word differs between
        // hypotheses. Never resample, or redo the common independent blocks.
        let last = layout.total - 1;
        if self.scratch.received[last] == ERASED {
            // Both hypotheses have exactly the same erasure set. The second
            // needs only its independent observed-bit check and count.
            let block = self.scratch.correct_block(&mut self.field, layout, start, 0, deadline).ok()?;
            if !(common_evidence || block.has_non_erasure_check) { return None; }
            let word = self.scratch.block[(last - start) / layout.stride];
            let priming_only = self.scratch.primed_correction(word, corners) == Some(0);
            let corrected = common + block.corrected - u16::from(priming_only);
            return self.scratch.parse(layout, corrected, &mut self.result, deadline).ok();
        }
        let mut accepted = false;
        for ignored_corners in [0, corners] {
            let block = match self.scratch.correct_block(
                &mut self.field, layout, start, ignored_corners, deadline,
            ) {
                Ok(result) => result,
                Err(CorrectionError::Deadline) => return None,
                Err(_) => continue,
            };
            if !(common_evidence || block.has_non_erasure_check) { continue; }
            let corrected = common + block.corrected;
            if accepted && !block.changed_data {
                // Identical mask and systematic words also imply identical grammar.
                self.result.corrected_codewords = self.result.corrected_codewords.min(corrected);
                continue;
            }
            let destination = if accepted { &mut self.trial } else { &mut self.result };
            match self.scratch.parse(layout, corrected, destination, deadline) {
                Err(CorrectionError::Deadline) => return None,
                Err(_) => continue,
                Ok(()) => {}
            }
            if accepted {
                if !self.result.same_message(&self.trial) {
                    return None;
                }
                self.result.corrected_codewords = self.result.corrected_codewords.min(self.trial.corrected_codewords);
            }
            accepted = true;
        }
        (accepted && !expired(deadline)).then_some(())
    }
}

#[cfg(test)]
#[path = "grid_tests.rs"]
mod grid_tests;
