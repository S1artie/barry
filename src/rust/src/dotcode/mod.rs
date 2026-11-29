// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

//! Owned AIM DotCode grid, message and original-pixel source paths.

mod grid;
mod payload;
pub(crate) mod source;

pub(crate) use grid::GridDecoder;
use payload::Payload;

/// Maximum data words: at 199×200, 1471 data + 738 parity words and a 2-bit mask.
pub(crate) const MAX_DATA_WORDS: usize = 1471;
/// Every four words can yield ten bytes in the date expansion. Other words
/// emit at most two bytes each, plus at most nine macro envelope bytes total.
pub(crate) const MAX_BYTES: usize = MAX_DATA_WORDS / 4 * 10 + MAX_DATA_WORDS % 4 * 2 + 9;
/// Each ECI needs at least two words, including radix-coded binary groups.
pub(crate) const MAX_ECI: usize = MAX_DATA_WORDS / 2;
/// ASCII/UTF-8 does not grow on projection; each Latin-1 byte grows to at most two.
pub(crate) const MAX_TEXT_BYTES: usize = 2 * MAX_BYTES;
/// Maximum ECI assignment represented by the DotCode channel.
pub(crate) const MAX_ECI_ASSIGNMENT: u32 = 811_799;
pub(crate) const UNKNOWN: u8 = 2;

const _: () = {
    const ELIGIBLE: usize = 199 * 200 / 2;
    const fn sites(words: usize) -> usize { 2 + 9 * (words + 3 + words / 2) }
    assert!(sites(MAX_DATA_WORDS) <= ELIGIBLE && sites(MAX_DATA_WORDS + 1) > ELIGIBLE);
    assert!(MAX_TEXT_BYTES <= 8192 && MAX_BYTES <= u16::MAX as usize);
};

/// Single fitted symbol result. A cleared record has zero dimensions.
#[derive(Debug)]
pub(crate) struct Record {
    pub(crate) rows: u16,
    pub(crate) columns: u16,
    pub(crate) mask: u8,
    pub(crate) corrected_codewords: u16,
    pub(crate) payload: Payload,
    pub(crate) has_text: bool,
}

impl Record {
    pub(crate) const fn new() -> Self {
        Self { rows: 0, columns: 0, mask: 0, corrected_codewords: 0,
            payload: Payload::new(), has_text: false }
    }

    pub(crate) fn clear(&mut self) {
        self.rows = 0;
        self.columns = 0;
        self.mask = 0;
        self.corrected_codewords = 0;
        self.payload.clear();
        self.has_text = false;
    }

    pub(crate) fn copy_from(&mut self, other: &Self) {
        self.rows = other.rows;
        self.columns = other.columns;
        self.mask = other.mask;
        self.corrected_codewords = other.corrected_codewords;
        self.payload.copy_from(&other.payload);
        self.has_text = other.has_text;
    }

    pub(crate) fn same_message(&self, other: &Self) -> bool {
        self.rows == other.rows && self.columns == other.columns && self.mask == other.mask
            && self.payload.same_message(&other.payload)
    }
}

/// Number of data words selected by the physical bank, independent of payload.
pub(crate) fn data_words(rows: u16, columns: u16) -> Option<usize> {
    if !(5..=200).contains(&rows) || !(5..=200).contains(&columns) || (rows + columns) % 2 != 1 {
        return None;
    }
    let eligible = usize::from(rows) * usize::from(columns) / 2;
    let available = (eligible - 2) / 9;
    let data = (2 * available.saturating_sub(3) + 1) / 3;
    (data != 0).then_some(data)
}
