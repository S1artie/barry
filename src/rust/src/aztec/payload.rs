// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Aztec ISO/IEC 24778 high-level controls and conservative text projection.

use crate::clock::perf_counter;

use super::{MAX_BYTES, MAX_ECI};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct Eci {
    pub(crate) offset: u32,
    pub(crate) assignment: u32,
}

pub(crate) struct Payload {
    pub(crate) bytes: Vec<u8>,
    pub(crate) text: String,
    pub(crate) has_text: bool,
    pub(crate) eci: Vec<Eci>,
    pub(crate) gs1: bool,
    pub(crate) sequence_index: i32,
    pub(crate) sequence_count: u32,
    pub(crate) sequence_id: Vec<u8>,
}

impl Payload {
    pub(super) fn new() -> Self {
        Self { bytes: Vec::with_capacity(MAX_BYTES), text: String::with_capacity(MAX_BYTES),
               has_text: false, eci: Vec::with_capacity(MAX_ECI), gs1: false,
               sequence_index: -1, sequence_count: 0, sequence_id: Vec::with_capacity(MAX_BYTES) }
    }

    fn clear(&mut self) {
        self.bytes.clear();
        self.text.clear();
        self.has_text = false;
        self.eci.clear();
        self.gs1 = false;
        self.sequence_index = -1;
        self.sequence_count = 0;
        self.sequence_id.clear();
    }

    fn push(&mut self, header: &mut Header, byte: u8) -> Option<()> {
        match *header {
            Header::Done => {
                if self.bytes.len() + self.sequence_id.len() == MAX_BYTES {
                    return None;
                }
                self.bytes.push(byte);
            }
            Header::First if byte == b' ' => *header = Header::Identifier,
            Header::Identifier if byte != b' ' => {
                if self.sequence_id.len() == MAX_BYTES {
                    return None;
                }
                self.sequence_id.push(byte);
            }
            Header::Identifier if !self.sequence_id.is_empty() => *header = Header::Index,
            Header::First | Header::Index if byte.is_ascii_uppercase() => {
                self.sequence_index = i32::from(byte - b'A');
                *header = Header::Count;
            }
            Header::Count if (b'B'..=b'Z').contains(&byte) => {
                self.sequence_count = u32::from(byte - b'A') + 1;
                if self.sequence_index as u32 >= self.sequence_count {
                    return None;
                }
                *header = Header::Done;
            }
            _ => return None,
        }
        Some(())
    }

    fn project_text(&mut self, deadline: f64) -> Option<()> {
        // Each ECI describes a new segment, including zero-length transitions.
        let mut start = 0;
        let mut codec = None;
        self.has_text = true;
        for (i, next) in self.eci.iter().map(Some).chain(std::iter::once(None)).enumerate() {
            if i % 32 == 0 && perf_counter() >= deadline {
                return None;
            }
            let end = next.map_or(self.bytes.len(), |control| control.offset as usize);
            if !append_text(&mut self.text, &self.bytes[start..end], codec) {
                self.text.clear();
                self.has_text = false;
                break;
            }
            start = end;
            codec = next.map(|control| control.assignment);
        }
        (perf_counter() < deadline).then_some(())
    }

    pub(super) fn parse(&mut self, bits: &[u8], word_width: usize, deadline: f64) -> Option<()> {
        self.clear();
        let mut input = Bits { bits, cursor: 0 };
        // The initial MIXED latch followed immediately by the UPPER latch is
        // the structured-append introducer, not two ordinary table switches.
        let mut header = if bits.len() >= 10 && input.read(10)? == ((29 << 5) | 29) {
            Header::First
        } else {
            input.cursor = 0;
            Header::Done
        };
        let (mut active, mut latched) = (Table::Upper, Table::Upper);
        let mut symbols = 0;
        while input.cursor < bits.len() {
            symbols += 1;
            if symbols % 32 == 1 && perf_counter() >= deadline {
                return None;
            }
            // At a token boundary the final word can contain up to B−1 pad
            // ones. Do not interpret them as an incomplete binary-shift code.
            if active == latched && input.remaining() < word_width
                && bits[input.cursor..].iter().all(|&bit| bit == 1)
            {
                input.cursor = bits.len();
                break;
            }
            let code = input.read(if active == Table::Digit { 4 } else { 5 })?;
            match active.token(code as u8) {
                Token::Byte(byte) => {
                    self.push(&mut header, byte)?;
                    active = latched;
                }
                Token::Pair(pair) => {
                    for byte in pair {
                        self.push(&mut header, byte)?;
                    }
                    active = latched;
                }
                Token::Latch(next) => {
                    latched = next;
                    active = next;
                }
                Token::Shift(next) => active = next,
                Token::Binary => {
                    let mut count = input.read(5)?;
                    if count == 0 {
                        count = input.read(11)? + 31;
                    }
                    if count * 8 > input.remaining() {
                        return None;
                    }
                    for i in 0..count {
                        if i % 128 == 0 && perf_counter() >= deadline {
                            return None;
                        }
                        self.push(&mut header, input.read(8)? as u8)?;
                    }
                    active = latched;
                }
                Token::Flag => {
                    if header != Header::Done {
                        return None;
                    }
                    match input.read(3)? {
                        0 if self.bytes.is_empty() && self.eci.is_empty() && !self.gs1 => self.gs1 = true,
                        0 => self.push(&mut header, 0x1d)?,
                        7 => return None,
                        digits => {
                            let mut value = 0;
                            for _ in 0..digits {
                                let digit = input.read(4)?;
                                if !(2..=11).contains(&digit) {
                                    return None;
                                }
                                value = 10 * value + digit as u32 - 2;
                            }
                            if self.eci.len() == MAX_ECI {
                                return None;
                            }
                            self.eci.push(Eci { offset: self.bytes.len() as u32, assignment: value });
                        }
                    }
                    active = latched;
                }
            }
        }
        if active != latched || header != Header::Done {
            return None;
        }
        self.project_text(deadline)
    }
}

fn append_text(text: &mut String, bytes: &[u8], codec: Option<u32>) -> bool {
    match codec {
        None | Some(26) => {
            if (codec.is_none() && !bytes.is_ascii()) || text.len() + bytes.len() > MAX_BYTES {
                return false;
            }
            if let Ok(value) = std::str::from_utf8(bytes) {
                text.push_str(value);
                true
            } else {
                false
            }
        }
        Some(3) => {
            let units = bytes.len() + bytes.iter().filter(|&&byte| byte >= 128).count();
            if text.len() + units > MAX_BYTES {
                return false;
            }
            text.extend(bytes.iter().copied().map(char::from));
            true
        }
        _ => false,
    }
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Header {
    Done,
    First,
    Identifier,
    Index,
    Count,
}

struct Bits<'a> {
    bits: &'a [u8],
    cursor: usize,
}

impl Bits<'_> {
    fn remaining(&self) -> usize {
        self.bits.len() - self.cursor
    }

    fn read(&mut self, count: usize) -> Option<usize> {
        let part = self.bits.get(self.cursor..self.cursor + count)?;
        self.cursor += count;
        Some(part.iter().fold(0, |acc, &bit| (acc << 1) | usize::from(bit)))
    }
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Table {
    Upper,
    Lower,
    Mixed,
    Digit,
    Punct,
}

enum Token {
    Byte(u8),
    Pair([u8; 2]),
    Latch(Table),
    Shift(Table),
    Binary,
    Flag,
}

impl Table {
    fn token(self, code: u8) -> Token {
        use Table::*;
        use Token::*;
        match (self, code) {
            (Punct, 0) => Flag,
            (Punct, 1) => Byte(b'\r'),
            (Punct, 2) => Pair(*b"\r\n"),
            (Punct, 3) => Pair(*b". "),
            (Punct, 4) => Pair(*b", "),
            (Punct, 5) => Pair(*b": "),
            (Punct, 6..=30) => Byte(b"!\"#$%&'()*+,-./:;<=>?[]{}"[(code - 6) as usize]),
            (Punct, 31) => Latch(Upper),
            (_, 0) => Shift(Punct),
            (_, 1) => Byte(b' '),
            (Upper, 2..=27) => Byte(b'A' + code - 2),
            (Lower, 2..=27) => Byte(b'a' + code - 2),
            (Mixed, 2..=14) => Byte(code - 1),
            (Mixed, 15..=19) => Byte(0x1b + code - 15),
            (Mixed, 20..=27) => Byte(b"@\\^_`|~\x7f"[(code - 20) as usize]),
            (Digit, 2..=11) => Byte(b'0' + code - 2),
            (Digit, 12) => Byte(b','),
            (Digit, 13) => Byte(b'.'),
            (Digit, 14) | (Mixed, 29) => Latch(Upper),
            (Digit, 15) | (Lower, 28) => Shift(Upper),
            (Upper, 28) | (Mixed, 28) => Latch(Lower),
            (Upper | Lower, 29) => Latch(Mixed),
            (Upper | Lower, 30) => Latch(Digit),
            (Mixed, 30) => Latch(Punct),
            (Upper | Lower | Mixed, 31) => Binary,
            _ => unreachable!(),
        }
    }
}
