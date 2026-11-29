// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Shared ordinary Compact and Full-Range Aztec reader. Module coordinates are
//! centered at the bullseye; physical grid indices include reference lines.

mod payload;
mod record;
pub(crate) mod source;

use crate::binary_rs;
use crate::clock::perf_counter;
pub(crate) use payload::Payload;
pub(crate) use record::Record;

pub(crate) const MAX_SIDE: usize = 151;
const MAX_BITS: usize = 19_968;
const MAX_WORDS: usize = 1_664;
pub(crate) const MAX_BYTES: usize = 8_192;
pub(crate) const MAX_ECI: usize = 1_664;
pub(crate) const UNKNOWN: u8 = 2;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct Mode {
    pub(crate) compact: bool,
    pub(crate) layers: u8,
    pub(crate) data_words: u16,
    pub(crate) mode_corrections: u8,
    pub(crate) reader_initialization: bool,
    orientation: u8,
}

impl Mode {
    fn base(self) -> usize {
        4 * usize::from(self.layers) + if self.compact { 11 } else { 14 }
    }

    pub(crate) fn side(self) -> usize {
        let base = self.base();
        if self.compact { base } else { base + 1 + 2 * ((base / 2 - 1) / 15) }
    }

    pub(crate) fn word_capacity(self) -> u16 {
        let layers = usize::from(self.layers);
        (layer_bits(self.compact, layers) / word_width(layers)) as u16
    }

    pub(crate) fn oriented(self, x: i32, y: i32) -> (i32, i32) {
        orient(self.orientation, x, y)
    }
}

fn orient(orientation: u8, x: i32, y: i32) -> (i32, i32) {
    let x = if orientation & 4 == 0 { x } else { -x };
    match orientation & 3 {
        0 => (x, y),
        1 => (-y, x),
        2 => (-x, -y),
        _ => (y, -x),
    }
}

fn word_width(layers: usize) -> usize {
    match layers {
        1..=2 => 6,
        3..=8 => 8,
        9..=22 => 10,
        _ => 12,
    }
}

fn layer_bits(compact: bool, layers: usize) -> usize {
    ((if compact { 88 } else { 112 }) + 16 * layers) * layers
}

/// Mode correction is independent of size-appropriate payload decoding.
pub(crate) struct GridDecoder {
    rs: binary_rs::Scratch,
    words: Box<[u16]>,
    erased: Box<[bool]>,
    bits: Box<[u8]>,
    pub(crate) payload: Payload,
}

impl GridDecoder {
    pub(crate) fn new() -> Self {
        Self { rs: binary_rs::Scratch::new(MAX_WORDS), words: vec![0; MAX_WORDS].into_boxed_slice(),
               erased: vec![false; MAX_WORDS].into_boxed_slice(),
               bits: vec![0; MAX_BITS].into_boxed_slice(), payload: Payload::new() }
    }

    #[cfg(test)]
    fn identify(&mut self, sample: impl Fn(i32, i32) -> u8, side: Option<usize>,
                deadline: f64) -> Option<Mode> {
        ModeReader(&mut self.rs).identify(sample, side, deadline)
    }
}

struct ModeReader<'a>(&'a mut binary_rs::Scratch);

impl ModeReader<'_> {

    /// Cells are logical dark=1, light=0, unknown=2. Finder, marks and mode
    /// must support one ordinary symbol. `side` is known only on the grid path.
    fn identify(&mut self, sample: impl Fn(i32, i32) -> u8, side: Option<usize>,
                          deadline: f64) -> Option<Mode> {
        if side.is_some_and(|n| !(15..=MAX_SIDE).contains(&n) || n % 2 == 0) {
            return None;
        }
        let mut selected = None;
        for compact in [true, false] {
            let radius = if compact { 5 } else { 7 };
            if perf_counter() >= deadline || !finder(&sample, radius as i32) {
                continue;
            }
            for orientation in 0..8 {
                let at = |x, y| {
                    let (x, y) = orient(orientation, x, y);
                    sample(x, y)
                };
                if !marks(&at, radius as i32) {
                    continue;
                }
                let Some(mode) = self.mode(&at, compact, orientation, deadline) else { continue; };
                if side.is_some_and(|n| n != mode.side()) {
                    continue;
                }
                if selected.is_some() {
                    return None;
                }
                selected = Some(mode);
            }
        }
        if perf_counter() >= deadline { None } else { selected }
    }

    fn mode(&mut self, at: &impl Fn(i32, i32) -> u8, compact: bool, orientation: u8,
            deadline: f64) -> Option<Mode> {
        let mut words = [0; 10];
        let mut erased = [false; 10];
        let (radius, bank, data) = if compact { (5, 7, 2) } else { (7, 10, 4) };
        let mut i = 0;
        for side in 0..4 {
            for t in (2 - radius)..=(radius - 2) {
                if !compact && t == 0 { continue; }
                let value = match side {
                    0 => at(t, -radius),
                    1 => at(radius, t),
                    2 => at(-t, radius),
                    _ => at(-radius, -t),
                };
                erased[i / 4] |= value == UNKNOWN;
                words[i / 4] = (words[i / 4] << 1) | u16::from(value == 1);
                i += 1;
            }
        }
        let corrected = self.0.correct(&mut words[..bank], &erased[..bank], 4, bank - data, deadline)?;
        let bits = words[..data].iter().fold(0usize, |acc, &word| (acc << 4) | usize::from(word));
        let count_bits = if compact { 6 } else { 11 };
        let layers = (bits >> count_bits) + 1;
        let width = word_width(layers);
        let mut data_words = (bits & ((1 << count_bits) - 1)) + 1;
        let words = layer_bits(compact, layers) / width;
        let is_reader_init = data_words > words;
        if is_reader_init {
            let flag = 1 << (count_bits - 1);
            if (data_words - 1) & flag == 0 || (compact && layers != 1) || (!compact && layers > 22) {
                return None;
            }
            data_words -= flag;
        }
        if data_words + 3 > words {
            return None;
        }
        Some(Mode { compact, layers: layers as u8, data_words: data_words as u16,
                    mode_corrections: corrected as u8, reader_initialization: is_reader_init,
                    orientation })
    }
}

impl GridDecoder {

    /// Decode a grid whose cells use the same orientation as the mode sampler.
    /// Returns the number of changed payload words; callers only publish on success.
    pub(crate) fn decode(&mut self, mode: Mode, sample: impl Fn(i32, i32) -> u8,
                         deadline: f64) -> Option<usize> {
        let layers = usize::from(mode.layers);
        let width = word_width(layers);
        let data = usize::from(mode.data_words);
        let total_bits = layer_bits(mode.compact, layers);
        let total = total_bits / width;
        let alignment = total_bits % width;
        let words = &mut self.words[..total];
        let erased = &mut self.erased[..total];
        words.fill(0);
        erased.fill(false);
        let base = mode.base();
        let half = base / 2;
        let coordinate = |i: usize| -> i32 {
            if mode.compact {
                i as i32 - half as i32
            } else if i < half {
                let delta = half - i - 1;
                -((delta + delta / 15 + 1) as i32)
            } else {
                let delta = i - half;
                (delta + delta / 15 + 1) as i32
            }
        };
        let mut offset = 0;
        for layer in 0..layers {
            if perf_counter() >= deadline {
                return None;
            }
            let low = 2 * layer;
            let high = base - 1 - low;
            for side in 0..4 {
                for j in 0..high - low - 1 {
                    for k in 0..2 {
                        let (x, y) = match side {
                            0 => (low + k, low + j),
                            1 => (low + j, high - k),
                            2 => (high - k, high - j),
                            _ => (high - j, low + k),
                        };
                        if offset >= alignment {
                            let (x, y) = mode.oriented(coordinate(x), coordinate(y));
                            let value = sample(x, y);
                            let word = (offset - alignment) / width;
                            words[word] = (words[word] << 1) | u16::from(value == 1);
                            erased[word] |= value == UNKNOWN;
                        }
                        offset += 1;
                    }
                }
            }
        }
        debug_assert_eq!(offset, total_bits);
        let corrections = self.rs.correct(words, erased, width, total - data, deadline)?;
        let mask = (1 << width) - 1;
        let mut length = 0;
        for (i, &word) in words[..data].iter().enumerate() {
            if (i % 128 == 0 && perf_counter() >= deadline) || word == 0 || word == mask {
                return None;
            }
            let unused = usize::from(word == 1 || word == mask - 1);
            for shift in (unused..width).rev() {
                self.bits[length] = ((word >> shift) & 1) as u8;
                length += 1;
            }
        }
        self.payload.parse(&self.bits[..length], width, deadline)?;
        Some(corrections)
    }
}

fn finder(at: &impl Fn(i32, i32) -> u8, radius: i32) -> bool {
    if at(0, 0) != 1 {
        return false;
    }
    for d in 1..radius {
        let expected = u8::from(d % 2 == 0);
        let mut wrong = 0;
        for i in -d..d {
            wrong += i32::from(at(i, -d) != expected) + i32::from(at(d, i) != expected)
                + i32::from(at(-i, d) != expected) + i32::from(at(-d, -i) != expected);
        }
        if wrong > d {
            return false;
        }
    }
    true
}

fn marks(at: &impl Fn(i32, i32) -> u8, r: i32) -> bool {
    let d = r - 1;
    let dark = [(-r, -r), (-d, -r), (-r, -d), (r, -r), (r, -d), (r, d)];
    let light = [(d, -r), (r, r), (d, r), (-r, r), (-d, r), (-r, d)];
    dark.iter().filter(|&&(x, y)| at(x, y) != 1).count()
        + light.iter().filter(|&&(x, y)| at(x, y) != 0).count() <= 1
}

#[cfg(test)]
pub(crate) mod tests;

#[cfg(test)]
mod source_tests;

#[cfg(test)]
mod grid_vectors;
