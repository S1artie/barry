// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

//! Alternative QR payload layouts. Model 1 follows ISO/IEC 18004:2000 Annex M,
//! notably its rectangles, short leading word, and sequential data/parity
//! blocks. Micro follows ISO/IEC 18004:2015 §§7.3–7.8 (Tables 2, 3, 7, and 9).
//! Both use the decoder's existing bounded GF(256) and UTF-8 scratch.

use super::{QrMatrixDecoder, physical::{Header, MICRO_LAYOUTS, MicroLayout, extension_origins}};
use crate::QrSubtype;
use crate::algorithm::{barry_core__qr_alpha, barry_core__qr_mask, qr_sjis};

#[derive(Clone, Copy)]
struct BlockLayout {
    blocks: usize,
    data: usize,
    parity: usize,
    reserve: usize,
}

const fn block(blocks: usize, data: usize, parity: usize, reserve: usize) -> BlockLayout {
    BlockLayout { blocks, data, parity, reserve }
}

// Table M.1 total symbol words; the first occupies only four modules.
const MODEL1_TOTAL: [usize; 14] = [26, 46, 72, 100, 134, 170, 212, 256, 306, 358, 416, 476, 542, 610];

// Tables M.4–M.5 give equal-sized blocks within a version/level; table order
// here is L, M, Q, H. Reserves implement their reduced radii, together with
// the original 8.5.1 small-symbol protections where specified.
const MODEL1_LAYOUTS: [[BlockLayout; 4]; 14] = [
    [block(1, 19, 7, 3), block(1, 16, 10, 2), block(1, 13, 13, 1), block(1, 9, 17, 1)],
    [block(1, 36, 10, 2), block(1, 30, 16, 0), block(1, 24, 22, 0), block(1, 16, 30, 0)],
    [block(1, 57, 15, 1), block(1, 44, 28, 0), block(1, 36, 36, 0), block(1, 24, 48, 0)],
    [block(1, 80, 20, 0), block(1, 60, 40, 0), block(1, 50, 50, 0), block(1, 34, 66, 0)],
    [block(1, 108, 26, 0), block(1, 82, 52, 0), block(1, 68, 66, 0), block(2, 23, 44, 0)],
    [block(1, 136, 34, 0), block(2, 53, 32, 0), block(2, 43, 42, 0), block(2, 29, 56, 0)],
    [block(1, 170, 42, 0), block(2, 66, 40, 0), block(2, 54, 52, 0), block(3, 24, 46, 0)],
    [block(2, 104, 24, 0), block(2, 80, 48, 0), block(2, 64, 64, 0), block(3, 29, 56, 0)],
    [block(2, 123, 30, 0), block(2, 93, 60, 0), block(3, 52, 50, 0), block(3, 34, 68, 0)],
    [block(2, 145, 34, 0), block(2, 111, 68, 0), block(3, 61, 58, 0), block(4, 31, 58, 0)],
    [block(2, 168, 40, 0), block(4, 64, 40, 0), block(4, 52, 52, 0), block(5, 29, 54, 0)],
    [block(2, 192, 46, 0), block(4, 73, 46, 0), block(4, 61, 58, 0), block(5, 33, 62, 0)],
    [block(3, 144, 36, 0), block(4, 83, 52, 0), block(4, 69, 66, 0), block(6, 32, 58, 0)],
    [block(3, 163, 40, 0), block(4, 92, 60, 0), block(5, 62, 60, 0), block(6, 35, 66, 0)],
];

#[derive(Clone, Copy)]
enum Stream {
    Model1 { version: i64 },
    Micro { version: i64 },
}

impl Stream {
    /// Bit offset within the first GF(256) word and the untransmitted tail bits.
    fn half_words(self) -> (usize, usize) {
        match self {
            Self::Model1 { .. } => (4, 0),
            Self::Micro { version: 1 | 3 } => (0, 4),
            Self::Micro { .. } => (0, 0),
        }
    }
}

impl QrMatrixDecoder {
    pub(super) fn alternate_payload(&mut self, matrix: &[i64], header: Header, orientation: i64, polarity: i64) -> bool {
        self.error_code = 4;
        let stream = match header.subtype {
            QrSubtype::Model1 => {
                let version = (self._size - 17) / 4;
                self.level = (header.value >> 3) ^ 1;
                self.mask = header.value & 7;
                let slot = (version - 1) as usize;
                if !self.extract_model1(matrix, orientation, polarity, MODEL1_TOTAL[slot])
                    || !self.correct_alternate(MODEL1_LAYOUTS[slot][self.level as usize], true, false)
                {
                    return false;
                }
                Stream::Model1 { version }
            }
            QrSubtype::MicroQr => {
                let layout = MICRO_LAYOUTS[(header.value >> 2) as usize];
                self.level = layout.level;
                self.mask = header.value & 3;
                let short = layout.version % 2 == 1;
                if !self.extract_micro(matrix, orientation, polarity, layout)
                    || !self.correct_alternate(block(1, layout.data, layout.parity, layout.reserve), false, short)
                {
                    return false;
                }
                Stream::Micro { version: layout.version }
            }
            QrSubtype::Model2 => unreachable!("Model 2 uses its own data layout"),
        };
        self.error_code = 5;
        self.parse_alternate(stream)
    }

    /// M.7 stores bits LSB-first in each 2×4 or 4×2 rectangle, unlike the full
    /// QR zigzag. Only the initial word, just above the corner extension, is 2×2.
    fn extract_model1(&mut self, matrix: &[i64], orientation: i64, polarity: i64, total: usize) -> bool {
        let n = self._size;
        let mask = self.mask;
        let first_extension = extension_origins(n).next();
        let is_extension = |at| first_extension.is_some_and(|last| (13..=last).contains(&at) && (last - at) % 8 == 0);
        let mut index = 0;
        let mut rectangle = |owner: &mut Self, x, y, width, height| {
            let mut word = 0;
            let mut erased = false;
            for dy in 0..height {
                for dx in 0..width {
                    let (xx, yy) = (x + dx, y + dy);
                    let value = owner._transformed(matrix, xx, yy, orientation, polarity);
                    if value < 0 {
                        erased = true;
                    } else {
                        word |= (value ^ i64::from(barry_core__qr_mask(mask, xx, yy))) << (dy * width + dx);
                    }
                }
            }
            owner._words[index] = word;
            owner._unknown[index] = i64::from(erased);
            index += 1;
        };
        rectangle(self, n - 2, n - 4, 2, 2);
        for (x, start) in [(n - 2, n - 8), (n - 4, n - 4)] {
            for y in (9..=start).rev().step_by(4) {
                if x != n - 2 || !is_extension(y) {
                    rectangle(self, x, y, 2, 4);
                }
            }
        }
        for x in (9..=n - 8).rev().step_by(4) {
            if self._expired() {
                return false;
            }
            for y in (9..=n - 2).rev().step_by(2) {
                if y != n - 2 || !is_extension(x) {
                    rectangle(self, x, y, 4, 2);
                }
            }
            if x <= n - 12 {
                // Only the rightmost stripe meets the top-right separator
                // and format field on rows 7–8; interior stripes carry data.
                rectangle(self, x, 7, 4, 2);
                for y in [4, 2, 0] {
                    rectangle(self, x, y, 4, 2);
                }
            }
        }
        for x in [7, 4, 2, 0] {
            for y in (9..=n - 12).rev().step_by(4) {
                rectangle(self, x, y, 2, 4);
            }
        }
        index == total && !self._expired()
    }

    /// Micro starts at the lower right, alternating directions in column pairs;
    /// only row/column zero and the top-left 9×9 block are reserved. M1/M3 put
    /// the short word in the high bits of the final data coefficient for RS.
    fn extract_micro(&mut self, matrix: &[i64], orientation: i64, polarity: i64, layout: MicroLayout) -> bool {
        let n = self._size;
        let short = layout.version % 2 == 1;
        let mask = [1, 4, 6, 7][self.mask as usize];
        let mut index = 0;
        let mut count = 0;
        let mut word = 0;
        let mut erased = false;
        for (pair, right) in (1..n).rev().step_by(2).enumerate() {
            if self._expired() {
                return false;
            }
            for row in 1..n {
                let y = if pair % 2 == 0 { n - row } else { row };
                for x in [right, right - 1] {
                    if x <= 8 && y <= 8 {
                        continue;
                    }
                    let value = self._transformed(matrix, x, y, orientation, polarity);
                    word <<= 1;
                    if value < 0 {
                        erased = true;
                    } else {
                        word |= value ^ i64::from(barry_core__qr_mask(mask, x, y));
                    }
                    count += 1;
                    let is_short = short && index + 1 == layout.data;
                    if count == if is_short { 4 } else { 8 } {
                        self._words[index] = if is_short { word << 4 } else { word };
                        self._unknown[index] = i64::from(erased);
                        index += 1;
                        count = 0;
                        word = 0;
                        erased = false;
                    }
                }
            }
        }
        index == layout.data + layout.parity && count == 0
    }

    fn correct_alternate(&mut self, layout: BlockLayout, leading_half: bool, trailing_half: bool) -> bool {
        let BlockLayout { blocks, data, parity, reserve } = layout;
        let data_count = blocks * data;
        let mut corrections = 0;
        for b in 0..blocks {
            if self._expired() {
                return false;
            }
            let mut erasures = 0;
            // M.6 stores all sequential data blocks, then all parity blocks.
            // Any remaining full-size symbol words are outside RS and ignored.
            let data_at = b * data;
            let parity_at = data_count + b * parity;
            let sources = (data_at..data_at + data).chain(parity_at..parity_at + parity);
            for (i, source) in sources.enumerate() {
                self._block[i] = self._words[source];
                if self._unknown[source] != 0 {
                    self._erasures[erasures] = i as i64;
                    erasures += 1;
                }
            }
            // Honor the small-symbol erasure prohibition as well as the
            // mixed error/erasure radius and its high-erasure protection.
            if erasures != 0 && (parity < 8 || reserve != 0 && 2 * erasures >= parity) {
                return false;
            }
            let reserve = if 2 * erasures > parity { reserve.max(3) } else { reserve };
            if !self.correct_with_budget((data + parity) as i64, parity as i64, erasures as i64, (parity - reserve) as i64) {
                return false;
            }
            if leading_half && b == 0 && self._block[0] & 0xf0 != 0
                || trailing_half && self._block[data - 1] & 0x0f != 0
            {
                return false;
            }
            corrections += self._block_corrections;
            self._data[data_at..data_at + data].copy_from_slice(&self._block[..data]);
        }
        self._data_count = data_count as i64;
        self.corrected_codewords = corrections;
        true
    }

    fn parse_alternate(&mut self, stream: Stream) -> bool {
        let (lead, tail) = stream.half_words();
        let limit = self._data_count as usize * 8 - tail;
        let bit = std::cell::Cell::new(lead);
        let terminator = match stream {
            Stream::Model1 { .. } => 4,
            Stream::Micro { version } => 2 * version as usize + 1,
        };
        let mut saw_payload = false;
        let mut read = |owner: &Self, width| -> Option<i64> {
            let at = bit.get();
            let field = read_bits(&owner._data, at, limit, width)?;
            bit.set(at + width);
            Some(field)
        };
        loop {
            if self._expired() {
                return false;
            }
            let at = bit.get();
            let end_width = terminator.min(limit - at);
            if read_bits(&self._data, at, limit, end_width) == Some(0) {
                bit.set(at + end_width);
                break;
            }
            let (mode, count_width) = match stream {
                Stream::Model1 { version } => {
                    let Some(tag) = read(self, 4) else { return false };
                    let wide = version >= 10;
                    let width = match tag {
                        1 => if wide { 12 } else { 10 },
                        2 => if wide { 11 } else { 9 },
                        4 => if wide { 16 } else { 8 },
                        8 => if wide { 10 } else { 8 },
                        3 if !saw_payload && self.sequence_index < 0 => {
                            let (Some(index), Some(count), Some(parity)) = (read(self, 4), read(self, 4), read(self, 8)) else {
                                return false;
                            };
                            if index > count {
                                return false;
                            }
                            self.sequence_index = index;
                            self.sequence_count = count + 1;
                            self.sequence_parity = parity;
                            continue;
                        }
                        _ => return false,
                    };
                    (tag, width)
                }
                Stream::Micro { version } => {
                    let Some(tag) = read(self, version as usize - 1) else { return false };
                    let width = version as usize + match tag {
                        0 => 2,
                        1 | 2 => 1,
                        3 => 0,
                        _ => return false,
                    };
                    (1 << tag, width)
                }
            };
            let Some(count) = read(self, count_width) else { return false };
            if count == 0 || !self.alternate_segment(stream, mode, count, &mut read) {
                return false;
            }
            saw_payload = true;
        }
        if !saw_payload {
            return false;
        }
        let at = bit.get();
        let align = (at.next_multiple_of(8).min(limit)) - at;
        if read(self, align) != Some(0) {
            return false;
        }
        let mut pad = 0xec;
        while limit - bit.get() >= 8 {
            if read(self, 8) != Some(pad) {
                return false;
            }
            pad ^= 0xec ^ 0x11;
        }
        // M1/M3's unused final half-word is all zero, not a truncated EC pad.
        read(self, limit - bit.get()) == Some(0) && !self._expired()
    }

    fn alternate_segment(&mut self, stream: Stream, mode: i64, mut count: i64, read: &mut impl FnMut(&Self, usize) -> Option<i64>) -> bool {
        match mode {
            1 => {
                while count > 0 {
                    let size = count.min(3);
                    let (width, bound) = [(4, 10), (7, 100), (10, 1000)][size as usize - 1];
                    let Some(mut value) = read(self, width).filter(|&value| value < bound) else { return false };
                    let mut digit = bound / 10;
                    while digit > 0 {
                        if !self._emit(48 + value / digit) {
                            return false;
                        }
                        value %= digit;
                        digit /= 10;
                    }
                    count -= size;
                }
            }
            2 => {
                while count >= 2 {
                    let Some(value) = read(self, 11).filter(|&value| value < 45 * 45) else { return false };
                    if !self._emit(barry_core__qr_alpha(value / 45)) || !self._emit(barry_core__qr_alpha(value % 45)) {
                        return false;
                    }
                    count -= 2;
                }
                if count == 1 {
                    let Some(value) = read(self, 6).filter(|&value| value < 45) else { return false };
                    return self._emit(barry_core__qr_alpha(value));
                }
            }
            4 => {
                for _ in 0..count {
                    let Some(byte) = read(self, 8) else { return false };
                    let scalar = match stream {
                        Stream::Micro { .. } => byte, // default ISO-8859-1, no ECI
                        Stream::Model1 { .. } => match byte {
                            0x5c => 0x00a5,
                            0x7e => 0x203e,
                            0..=0x7f => byte,
                            0xa1..=0xdf => 0xff61 + byte - 0xa1,
                            _ => return false,
                        },
                    };
                    if !self._emit(scalar) {
                        return false;
                    }
                }
            }
            8 => {
                for _ in 0..count {
                    let Some(value) = read(self, 13) else { return false };
                    let offset = value / 192 * 256 + value % 192;
                    let sjis = offset + if offset < 0x1f00 { 0x8140 } else { 0xc140 };
                    let (lead, trail) = (sjis >> 8, sjis & 255);
                    if trail == 0x7f || !(0x40..=0xfc).contains(&trail)
                        || !((0x8140..=0x9ffc).contains(&sjis) || (0xe040..=0xebbf).contains(&sjis))
                    {
                        return false;
                    }
                    let row = if lead < 0xe0 { lead - 0x81 } else { lead - 0xe0 + 31 };
                    if !self._emit(qr_sjis(row * 189 + trail - 0x40)) {
                        return false;
                    }
                }
            }
            _ => return false,
        }
        true
    }
}

fn read_bits(data: &[i64], at: usize, limit: usize, width: usize) -> Option<i64> {
    (at + width <= limit).then(|| (at..at + width).fold(0, |value, bit| {
        (value << 1) | ((data[bit / 8] >> (7 - bit % 8)) & 1)
    }))
}
