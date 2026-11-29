// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

//! ISO/IEC 16023 MaxiCode: one staggered placement, three correction blocks,
//! and a message stream built only after all blocks have valid syndromes.

mod payload;
mod placement;

pub(crate) mod source;
use crate::binary_rs::Scratch;
use crate::clock::perf_counter;
use payload::Payload;

pub(crate) const ROWS: usize = 33;
pub(crate) const COLUMNS: usize = 30;
pub(crate) const MAX_BYTES: usize = 144;
pub(crate) const MAX_ECI: usize = 144;
pub(crate) const UNKNOWN: u8 = 2;
const WORDS: usize = 144;
const PRIMARY: usize = 20;
const BLOCK: usize = 62;
const STANDARD_DATA: usize = 42;
const ENHANCED_DATA: usize = 34;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub(crate) struct Carrier {
    pub(crate) postal: [u8; 9],
    pub(crate) postal_len: usize,
    pub(crate) country: [u8; 3],
    pub(crate) service: [u8; 3],
}

#[derive(Debug)]
pub(crate) struct Record {
    pub(crate) mode: u8,
    pub(crate) carrier: Option<Carrier>,
    pub(crate) payload: Payload,
    pub(crate) has_text: bool,
    pub(crate) primary_corrected: u8,
    pub(crate) secondary_corrected: u8,
}

impl Record {
    pub(crate) const fn new() -> Self {
        Self { mode: 0, carrier: None, payload: Payload::new(), has_text: false,
               primary_corrected: 0, secondary_corrected: 0 }
    }

    pub(crate) fn clear(&mut self) {
        self.mode = 0;
        self.carrier = None;
        self.payload.clear();
        self.has_text = false;
        self.primary_corrected = 0;
        self.secondary_corrected = 0;
    }

    pub(crate) fn copy_from(&mut self, source: &Self) {
        self.mode = source.mode;
        self.carrier = source.carrier;
        self.payload.copy_from(&source.payload);
        self.has_text = source.has_text;
        self.primary_corrected = source.primary_corrected;
        self.secondary_corrected = source.secondary_corrected;
    }
}

pub(crate) struct GridDecoder {
    correction: Scratch,
    words: [u16; WORDS],
    erasures: [bool; WORDS],
    block: [u16; BLOCK],
    block_erasures: [bool; BLOCK],
    message: [u16; 9 + 2 * STANDARD_DATA],
    pub(crate) result: Record,
}

impl GridDecoder {
    pub(crate) fn new() -> Self {
        Self { correction: Scratch::new(BLOCK), words: [0; WORDS], erasures: [false; WORDS],
               block: [0; BLOCK], block_erasures: [false; BLOCK], message: [0; 9 + 2 * STANDARD_DATA],
               result: Record::new() }
    }

    /// `sample` is called for logical data cells in their standard orientation.
    /// Missing cells mark the whole containing word as an erasure; other bits
    /// of that word remain observed and enter correction with the original clock.
    pub(crate) fn decode(&mut self, mut sample: impl FnMut(usize, usize) -> u8,
                         deadline: f64) -> Option<()> {
        self.result.clear();
        for (i, cells) in placement::CELLS.chunks_exact(6).enumerate() {
            if i % 16 == 0 && perf_counter() >= deadline {
                return None;
            }
            let (mut word, mut erased) = (0, false);
            for &(row, column) in cells {
                let bit = sample(usize::from(row), usize::from(column));
                erased |= bit == UNKNOWN;
                word = (word << 1) | u16::from(bit == 1);
            }
            self.words[i] = word;
            self.erasures[i] = erased;
        }
        self.decode_words(deadline)
    }

    fn decode_words(&mut self, deadline: f64) -> Option<()> {
        let primary = self.correction.correct(&mut self.words[..PRIMARY], &self.erasures[..PRIMARY],
                                              6, 10, deadline)?;
        let mode = (self.words[0] & 15) as u8;
        if !(2..=6).contains(&mode) || (mode >= 4 && self.words[0] != u16::from(mode)) {
            return None;
        }
        let (start, carrier) = if matches!(mode, 2 | 3) {
            (0, Some(carrier(&self.words[..10], mode)?))
        } else {
            self.message[..9].copy_from_slice(&self.words[1..10]);
            (9, None)
        };
        let data = if mode == 5 { ENHANCED_DATA } else { STANDARD_DATA };
        let mut secondary = 0;
        for parity_class in 0..=1 {
            for i in 0..BLOCK {
                let column = PRIMARY + 2 * i + parity_class;
                self.block[i] = self.words[column];
                self.block_erasures[i] = self.erasures[column];
            }
            secondary += self.correction.correct(&mut self.block, &self.block_erasures,
                                                 6, BLOCK - data, deadline)?;
            for i in 0..data {
                self.message[start + 2 * i + parity_class] = self.block[i];
            }
        }
        self.result.payload.parse(&self.message[..start + 2 * data], deadline)?;
        self.result.mode = mode;
        self.result.carrier = carrier;
        self.result.primary_corrected = primary as u8;
        self.result.secondary_corrected = secondary as u8;
        Some(())
    }
}

fn digits(mut value: u32, out: &mut [u8]) -> Option<()> {
    for digit in out.iter_mut().rev() {
        *digit = b'0' + (value % 10) as u8;
        value /= 10;
    }
    (value == 0).then_some(())
}

fn carrier(primary: &[u16], mode: u8) -> Option<Carrier> {
    // The routing fields are packed least-significant bit first across the
    // first ten six-bit words; mode occupies the first four bits.
    let bits = primary.iter().rev().fold(0u64, |acc, &word| (acc << 6) | u64::from(word));
    let mut out = Carrier::default();
    digits(((bits >> 40) & 1023) as u32, &mut out.country)?;
    digits(((bits >> 50) & 1023) as u32, &mut out.service)?;
    if mode == 2 {
        let len = ((bits >> 34) & 63) as usize;
        if !(1..=out.postal.len()).contains(&len) {
            return None;
        }
        digits(((bits >> 4) & ((1 << 30) - 1)) as u32, &mut out.postal[..len])?;
        out.postal_len = len;
    } else {
        for (i, character) in out.postal[..6].iter_mut().enumerate() {
            let word = ((bits >> (4 + 6 * (5 - i))) & 63) as u8;
            *character = match word {
                1..=26 => b'A' + word - 1,
                32 | 34..=58 => word,
                _ => return None,
            };
        }
        out.postal_len = 6;
    }
    Some(out)
}

#[cfg(test)]
mod tests;
