// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

//! Physical Han Xin decoding. The sampler is oriented by the original-pixel locator.

use super::{Symbol, UNKNOWN};
use crate::{binary_rs, clock::perf_counter};

mod layout;
use layout::{Layout, LAYOUTS, MAX_BLOCK_WORDS, MAX_DATA_WORDS, MAX_WORDS};

const MAX_SIZE: usize = 189;
const MIN_SIZE: usize = 23;
const INTERLEAVE: usize = 13;
const STRUCTURE_BITS: usize = 28;

pub(crate) struct GridDecoder {
    rs: binary_rs::Scratch,
    reserved_version: u8,
    reserved: Box<[bool]>,
    words: Box<[u16]>,
    erased: Box<[bool]>,
    data: Box<[u8]>,
}

// Side = 2*version+21, as in pinned Zint:
// https://github.com/zint/zint/blob/4896136bdbebb1a0908a5cc419513efa5bf4bf70/backend/hanxin.c#L1618
fn version_for_size(size: usize) -> Option<u8> {
    ((MIN_SIZE..=MAX_SIZE).contains(&size) && size & 1 == 1)
        .then(|| ((size - 21) / 2) as u8)
}

fn version_layout(version: u8) -> Option<&'static Layout> {
    LAYOUTS.get(usize::from(version.checked_sub(1)?))
}

/// The physical ceiling for changed codewords, including erasures, for an accepted block stream.
pub(crate) fn check_words(version: u8, level: u8) -> Option<u16> {
    let blocks = version_layout(version)?.blocks.get(usize::from(level.checked_sub(1)?))?;
    Some(blocks.iter().map(|&[count, _, parity]| u16::from(count) * u16::from(parity)).sum())
}

impl GridDecoder {
    pub(crate) fn new() -> Self {
        Self {
            rs: binary_rs::Scratch::new(MAX_BLOCK_WORDS),
            reserved_version: 0,
            reserved: vec![false; MAX_SIZE * MAX_SIZE].into_boxed_slice(),
            words: vec![0; MAX_WORDS].into_boxed_slice(),
            erased: vec![false; MAX_WORDS].into_boxed_slice(),
            data: vec![0; MAX_DATA_WORDS].into_boxed_slice(),
        }
    }

    /// Check only the protected structural code, never the payload. Samples are
    /// (row, column) in writer orientation (the distinct inward finder is bottom left).
    pub(crate) fn metadata(&mut self, size: usize, mut sample: impl FnMut(usize, usize) -> u8,
                           deadline: f64) -> Option<Symbol> {
        let version = version_for_size(size)?;
        if perf_counter() >= deadline {
            return None;
        }
        let edge = size - 1;
        let mut copies = [[UNKNOWN; STRUCTURE_BITS]; 2];
        for bit in 0..STRUCTURE_BITS {
            let (row, col) = structure_position(size, bit);
            copies[0][bit] = sample(row, col);
            copies[1][bit] = sample(edge - row, edge - col);
        }
        let a = self.correct_structure(&copies[0], deadline);
        let b = self.correct_structure(&copies[1], deadline);
        let encoded = match (a, b) {
            // Two independently protected replicas must not contradict each other.
            (Some(a), Some(b)) if a != b => return None,
            (Some(value), _) | (_, Some(value)) => value,
            (None, None) => {
                // Complementary observations can recover a third read; never
                // guess a bit that both known observations disagree on.
                let merged = std::array::from_fn(|i| match (copies[0][i], copies[1][i]) {
                    (a, b) if a == b || b == UNKNOWN => a,
                    (UNKNOWN, b) => b,
                    _ => UNKNOWN,
                });
                self.correct_structure(&merged, deadline)?
            }
        };
        // Version + 20 (8 bits), level - 1 (2), encoded mask index (2), MSB first:
        // https://github.com/zint/zint/blob/4896136bdbebb1a0908a5cc419513efa5bf4bf70/backend/hanxin.c#L1160-L1175
        // (hx_set_function_info) and BWIPP funval (L1653).
        if encoded >> 4 != u16::from(version) + 20 || perf_counter() >= deadline {
            return None;
        }
        Some(Symbol { version, level: ((encoded >> 2) & 3) as u8 + 1, mask: (encoded & 3) as u8 })
    }

    fn correct_structure(&mut self, bits: &[u8; STRUCTURE_BITS], deadline: f64) -> Option<u16> {
        let mut words = [0; 7];
        let mut erased = [false; 7];
        for (i, chunk) in bits.chunks_exact(4).enumerate() {
            for &bit in chunk {
                words[i] = (words[i] << 1) | u16::from(bit == 1);
                erased[i] |= bit == UNKNOWN;
            }
        }
        // Three data nibbles, four GF(16) check nibbles (0x13, roots α through α⁴).
        // Ignore the six following *unprotected* bits: zero in Zint, 010101 in BWIPP.
        // https://github.com/zint/zint/blob/4896136bdbebb1a0908a5cc419513efa5bf4bf70/backend/hanxin.c#L1164-L1192
        // https://github.com/bwipp/postscriptbarcode/blob/3f2f6f316c6647411614caf34ce2893725f553eb/src/hanxin.ps.src#L1653-L1661
        self.rs.correct(&mut words, &erased, 4, 4, deadline)?;
        Some((words[0] << 8) | (words[1] << 4) | words[2])
    }

    /// Undo physical rearrangement and correct each shortened payload block.
    /// The returned byte bank is candidate-local and borrowed until the next decode.
    pub(crate) fn decode(&mut self, size: usize, symbol: Symbol,
                         mut sample: impl FnMut(usize, usize) -> u8,
                         deadline: f64) -> Option<(&[u8], u16)> {
        if version_for_size(size)? != symbol.version || symbol.mask > 3 || perf_counter() >= deadline {
            return None;
        }
        let layout = version_layout(symbol.version)?;
        let blocks = layout.blocks.get(usize::from(symbol.level.checked_sub(1)?))?;
        let total = usize::from(layout.modules) / 8;
        let reserved = &mut self.reserved[..size * size];
        if self.reserved_version != symbol.version {
            reserve(size, layout, reserved);
            self.reserved_version = symbol.version;
        }

        // Picket order is each residue class modulo 13 in turn. Write bytes
        // into block order directly. See Zint hx_make_picket_fence and BWIPP
        // "Split codewords into groups of 13" (L1334–L1342).
        // https://github.com/zint/zint/blob/4896136bdbebb1a0908a5cc419513efa5bf4bf70/backend/hanxin.c#L1215-L1230
        let (mut group, mut dest) = (0, 0);
        let (mut word, mut missing, mut bits) = (0, false, 0);
        // Row-major, one byte MSB first. Remainder modules are not codewords.
        // https://github.com/zint/zint/blob/4896136bdbebb1a0908a5cc419513efa5bf4bf70/backend/hanxin.c#L1660-L1673
        // https://github.com/bwipp/postscriptbarcode/blob/3f2f6f316c6647411614caf34ce2893725f553eb/src/hanxin.ps.src#L1519-L1531
        'rows: for (row, row_reserved) in reserved.chunks_exact(size).enumerate() {
            if perf_counter() >= deadline {
                return None;
            }
            for (col, &skip) in row_reserved.iter().enumerate() {
                if skip {
                    continue;
                }
                let bit = sample(row, col);
                word <<= 1;
                if bit == UNKNOWN {
                    missing = true;
                } else {
                    word |= u16::from((bit == 1) ^ mask(symbol.mask, row + 1, col + 1));
                }
                bits += 1;
                if bits == 8 {
                    self.words[dest] = word;
                    self.erased[dest] = missing;
                    dest += INTERLEAVE;
                    if dest >= total {
                        group += 1;
                        if group == INTERLEAVE {
                            break 'rows;
                        }
                        dest = group;
                    }
                    (word, missing, bits) = (0, false, 0);
                }
            }
        }
        debug_assert_eq!(group, INTERLEAVE, "layout must fit its codewords");

        // Ordered blocks, each data then check words. Zint hx_add_ecc and
        // BWIPP rscodes / "Reassemble the codewords" (L1295–L1333).
        // https://github.com/zint/zint/blob/4896136bdbebb1a0908a5cc419513efa5bf4bf70/backend/hanxin.c#L1116-L1148
        let (mut offset, mut out, mut changed) = (0, 0, 0);
        for &[count, data, parity] in blocks {
            let (data, parity) = (usize::from(data), usize::from(parity));
            let n = data + parity;
            for _ in 0..count {
                let end = offset + n;
                let block = &mut self.words[offset..end];
                changed += self.rs.correct_han_xin(block, &self.erased[offset..end], parity, deadline)?;
                for (to, &from) in self.data[out..out + data].iter_mut().zip(&block[..data]) {
                    *to = from as u8;
                }
                out += data;
                offset = end;
            }
        }
        (perf_counter() < deadline).then_some((&self.data[..out], changed as u16))
    }
}

fn structure_position(size: usize, bit: usize) -> (usize, usize) {
    // Canonical pairs are related by a half turn. Zint hx_set_function_info:
    // https://github.com/zint/zint/blob/4896136bdbebb1a0908a5cc419513efa5bf4bf70/backend/hanxin.c#L1151-L1212
    // and BWIPP hanxin.funmap/functionmap:
    // https://github.com/bwipp/postscriptbarcode/blob/3f2f6f316c6647411614caf34ce2893725f553eb/src/hanxin.ps.src#L551-L570
    match bit {
        0..=8 => (8, bit),
        9..=16 => (16 - bit, 8),
        17..=24 => (bit - 17, size - 9),
        _ => (8, size - 9 + bit - 25),
    }
}

fn mask(index: u8, row: usize, col: usize) -> bool {
    // One-based coordinates, row then column. See Zint hx_apply_bitmask and
    // BWIPP hanxin.maskfuncs and its mask-layer scan (L1471–L1514).
    // https://github.com/zint/zint/blob/4896136bdbebb1a0908a5cc419513efa5bf4bf70/backend/hanxin.c#L1393-L1413
    match index {
        0 => false,
        1 => (row + col) % 2 == 0,
        2 => ((row + col) % 3 + col % 3) % 2 == 0,
        3 => (row % col + col % row + row % 3 + col % 3) % 2 == 0,
        _ => unreachable!(),
    }
}

fn reserve(size: usize, layout: &Layout, reserved: &mut [bool]) {
    reserved.fill(false);
    // Each corner reserves a 7×7 finder, one separator ring, and one
    // structural ring, i.e. 9×9, per Zint hx_setup_grid:
    // https://github.com/zint/zint/blob/4896136bdbebb1a0908a5cc419513efa5bf4bf70/backend/hanxin.c#L968-L1008
    for (row, col) in [(0, 0), (0, size - 9), (size - 9, 0), (size - 9, size - 9)] {
        for r in row..row + 9 {
            reserved[r * size + col..r * size + col + 9].fill(true);
        }
    }

    let regular = usize::from(layout.regular);
    let count = usize::from(layout.count);
    if count == 0 {
        return;
    }
    // Walk down from top and left from right. There are `count` full
    // intervals and one remainder interval whose endpoints share one module.
    // Zint hx_setup_grid and BWIPP "Alignment patterns":
    // https://github.com/zint/zint/blob/4896136bdbebb1a0908a5cc419513efa5bf4bf70/backend/hanxin.c#L1010-L1112
    // https://github.com/bwipp/postscriptbarcode/blob/3f2f6f316c6647411614caf34ce2893725f553eb/src/hanxin.ps.src#L1366-L1421
    let edge = size - 1;
    let remaining = edge - regular * count;
    let offset = |i| if i <= count { i * regular } else { edge };
    let step = |i| if i < count { regular } else { remaining };
    for i in 0..=count + 1 {
        let at = offset(i);
        // Only occupancy matters: assistant patterns reserve clipped 3×3 squares.
        // hx_setup_grid (L1019–L1068) staggers left/bottom versus right/top.
        if (i + count) % 2 == 1 {
            reserve_assistant(size, reserved, at, 0);
            reserve_assistant(size, reserved, edge, edge - at);
        }
        if i % 2 == 1 {
            reserve_assistant(size, reserved, at, edge);
            reserve_assistant(size, reserved, 0, edge - at);
        }
        // hx_plot_alignment (L929–L948): a top/right stroke and an inset
        // stroke one column left and one row down. Every other intersection
        // has these strokes, with the top-right intersection omitted.
        for j in (i % 2..=count + 1).step_by(2) {
            if i != 0 || j != 0 {
                reserve_strokes(size, reserved, at, edge - offset(j), step(i), step(j));
            }
        }
    }
}

fn reserve_assistant(size: usize, reserved: &mut [bool], row: usize, col: usize) {
    for r in row.saturating_sub(1)..(row + 2).min(size) {
        reserved[r * size + col.saturating_sub(1)..r * size + (col + 2).min(size)].fill(true);
    }
}

fn reserve_strokes(size: usize, reserved: &mut [bool], row: usize, col: usize,
                   height: usize, width: usize) {
    let left = col.saturating_sub(width);
    reserved[row * size + left..=row * size + col].fill(true);
    if col > 0 && row + 1 < size {
        reserved[(row + 1) * size + left.saturating_sub(1)..(row + 1) * size + col].fill(true);
    }
    for r in row + 1..(row + height).min(size) {
        reserved[r * size + col] = true;
        if col > 0 && r + 1 < size {
            reserved[(r + 1) * size + col - 1] = true;
        }
    }
}

#[cfg(test)]
mod tests;
