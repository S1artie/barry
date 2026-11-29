// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

//! Own Han Xin structure, message parsing, and independent source geometry.

mod grid;
mod payload;
pub(crate) mod source;

use crate::execution::MatrixImage;
use grid::GridDecoder;
use payload::{Parser, Payload};
use source::{Candidate, Frontend, Sampler};

pub(crate) const UNKNOWN: u8 = 2;

// Pinned Zint 4896136 backend/hanxin.h `hx_data_codewords`, independently
// checked against BWIPP 3f2f6f3 `hanxin.metrics`, give 3264 words at 84/L1.
const BITS: usize = 3264 * 8;
// BWIPP `hanxin.ind`/`termlen`: numeric is at most 3 octets per 10 bits,
// plus 14 entry/exit bits. Any additional productive mode costs ≥4 header
// bits plus ≥6 bits per octet (common Chinese is exactly 6 per octet).
// Two numeric segments would incur 28 overhead bits; GS1 adds 16 more,
// and its separators are less dense than digits. Thus mixed modes cannot
// gain a 7828th octet from the 8 bits left by the full numeric-only case.
pub(crate) const MAX_BYTES: usize = (BITS - 14) / 10 * 3;
// BWIPP `addeci`: four indicator bits plus a minimum eight-bit assignment.
pub(crate) const MAX_ECI: usize = BITS / 12;
// Pinned ECI/codec mapping described in payload.rs: single-byte projections
// preserve ASCII and expand a high byte to at most 3 UTF-8 bytes. Common
// Chinese consumes ≥6 bits/oct, 4-byte mode ≥25 bits for four octets, binary
// ≥8 bits/oct. UTF-16 projects at most 3 bytes per two input bytes, and
// all other multibyte projections obey this ceiling or preserve UTF-8.
pub(crate) const MAX_TEXT_BYTES: usize = BITS / 2;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(crate) struct Symbol {
    pub(crate) version: u8,
    pub(crate) level: u8,
    pub(crate) mask: u8,
}

pub(crate) fn check_words(version: u8, level: u8) -> Option<usize> {
    grid::check_words(version, level).map(usize::from)
}

#[derive(Debug)]
pub(crate) struct Record {
    pub(crate) symbol: Option<Symbol>,
    pub(crate) corrected_codewords: u16,
    pub(crate) payload: Payload,
    pub(crate) has_text: bool,
}

impl Record {
    pub(crate) fn new() -> Self {
        Self { symbol: None, corrected_codewords: 0, payload: Payload::new(), has_text: false }
    }

    pub(crate) fn clear(&mut self) {
        self.symbol = None;
        self.payload.clear();
        self.corrected_codewords = 0;
        self.has_text = false;
    }

    pub(crate) fn copy_from(&mut self, other: &Self) {
        self.symbol = other.symbol;
        self.corrected_codewords = other.corrected_codewords;
        self.payload.copy_from(&other.payload);
        self.has_text = other.has_text;
    }
}

pub(crate) struct Decoder {
    sampler: Sampler,
    grid: GridDecoder,
    parser: Parser,
    supplied: Option<Box<Frontend>>,
    pub(crate) result: Record,
    pub(crate) text: String,
}

impl Decoder {
    pub(crate) fn new() -> Self {
        Self { sampler: Sampler::new(), grid: GridDecoder::new(), parser: Parser::new(),
            supplied: None, result: Record::new(), text: String::with_capacity(MAX_TEXT_BYTES) }
    }

    pub(crate) fn reset(&mut self) {
        self.result.clear();
        self.text.clear();
        if let Some(frontend) = &mut self.supplied { frontend.reset(); }
    }

    pub(crate) fn supplied(&mut self, image: MatrixImage<'_>, corners: &[f64; 8], deadline: f64)
        -> Option<Candidate> {
        self.supplied.get_or_insert_with(|| Box::new(Frontend::new())).supplied(image, corners, deadline)
    }

    pub(crate) fn decode(&mut self, image: MatrixImage<'_>, candidate: Candidate, deadline: f64) -> Option<()> {
        self.result.clear();
        self.text.clear();
        let size = candidate.size();
        let matrix = self.sampler.prepare(image, candidate, deadline)?;
        let (data, corrected) = self.grid.decode(size, candidate.symbol, |r, c| matrix[r * size + c], deadline)?;
        self.result.has_text = self.parser.parse(&mut self.result.payload, &mut self.text, data, deadline)?;
        self.result.symbol = Some(candidate.symbol);
        self.result.corrected_codewords = corrected;
        Some(())
    }
}
