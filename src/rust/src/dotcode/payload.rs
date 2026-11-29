// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

//! Inverse DotCode compaction, independent of grid sampling and correction.
//! Control values and radix facts: Zint 2.15.0, `backend/dotcode.c` at
//! 4896136bdbebb1a0908a5cc419513efa5bf4bf70; see `NOTICE-DotCode`.
//! Independent-message separation is corroborated by the A/B/C FNC3 and
//! binary terminate/segment transitions of the public BWIPP writer:
//! <https://github.com/bwipp/postscriptbarcode/blob/e5b1bc9e0ac9b7e963dcae295cd50d335aacbbe1/src/dotcode.ps.src#L765-L779>

use crate::clock::perf_counter;

use super::{MAX_BYTES, MAX_DATA_WORDS, MAX_ECI, MAX_ECI_ASSIGNMENT, MAX_TEXT_BYTES};

const GS: u8 = 0x1d;
const FNC1: u16 = 107;
const FNC2: u16 = 108;
const FNC3: u16 = 109;
const PAD: u16 = 106;

// Beside a four-word date expansion (ten ASCII bytes), an ordinary word
// contributes at most two bytes, even after Latin-1 conversion. A standard
// macro adds nine ASCII bytes but consumes at least two words. Shift B
// followed by Macro 05, then 367 dates and one pair, attains 3681 bytes
// and 3681 UTF-8 bytes. A general macro takes four words and adds only seven.
// With a trailing short ECI instead of two body words, the largest live ECI
// offset is 3673 (the macro trailer follows it). Each ECI requires at least
// two words, and 735 short ECIs fit, including consecutive controls.

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct Eci {
    pub(crate) offset: u16,
    pub(crate) assignment: u32,
}

#[derive(Debug)]
pub(crate) struct Payload {
    bytes: [u8; MAX_BYTES],
    byte_len: usize,
    eci: [Eci; MAX_ECI],
    eci_len: usize,
    pub(crate) gs1: bool,
    pub(crate) reader_programming: bool,
    pub(crate) macro_format: Option<[u8; 2]>,
    pub(crate) sequence_index: Option<u8>,
    pub(crate) sequence_count: Option<u8>,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Set {
    A,
    B,
    C,
}

impl Payload {
    pub(crate) const fn new() -> Self {
        Self {
            bytes: [0; MAX_BYTES],
            byte_len: 0,
            eci: [Eci { offset: 0, assignment: 0 }; MAX_ECI],
            eci_len: 0,
            gs1: false,
            reader_programming: false,
            macro_format: None,
            sequence_index: None,
            sequence_count: None,
        }
    }

    pub(crate) fn clear(&mut self) {
        self.byte_len = 0;
        self.eci_len = 0;
        self.gs1 = false;
        self.reader_programming = false;
        self.macro_format = None;
        self.sequence_index = None;
        self.sequence_count = None;
    }

    pub(crate) fn bytes(&self) -> &[u8] {
        &self.bytes[..self.byte_len]
    }

    pub(crate) fn eci(&self) -> &[Eci] {
        &self.eci[..self.eci_len]
    }

    pub(crate) fn copy_from(&mut self, other: &Self) {
        self.bytes[..other.byte_len].copy_from_slice(other.bytes());
        self.byte_len = other.byte_len;
        self.eci[..other.eci_len].copy_from_slice(other.eci());
        self.eci_len = other.eci_len;
        self.gs1 = other.gs1;
        self.reader_programming = other.reader_programming;
        self.macro_format = other.macro_format;
        self.sequence_index = other.sequence_index;
        self.sequence_count = other.sequence_count;
    }

    pub(crate) fn same_message(&self, other: &Self) -> bool {
        self.gs1 == other.gs1
            && self.reader_programming == other.reader_programming
            && self.macro_format == other.macro_format
            && self.sequence_index == other.sequence_index
            && self.sequence_count == other.sequence_count
            && self.bytes() == other.bytes()
            && self.eci() == other.eci()
    }

    pub(crate) fn parse(&mut self, data: &[u16], deadline: f64) -> Option<()> {
        self.clear();
        let result = self.parse_message(data, deadline);
        if result.is_none() {
            self.clear();
        }
        result
    }

    fn parse_message(&mut self, data: &[u16], deadline: f64) -> Option<()> {
        if data.len() > MAX_DATA_WORDS || perf_counter() >= deadline || data.iter().any(|&w| w > 112) {
            return None;
        }
        let mut words = data;
        match *words.first()? {
            0..=100 => self.gs1 = true,
            FNC1 => words = &words[1..], // Initial non-GS1 escape, not a scanner byte.
            FNC3 => {
                self.reader_programming = true;
                words = &words[1..];
            }
            _ => (),
        }
        let mut set = Set::C;
        let mut trailer: &[u8] = b"";
        // B's first data word is special only at the lead. A leading Shift B
        // also reaches this position; later B words are the literal HT/FS/GS/RS.
        if words.len() == data.len() {
            if let [enter @ 102..=106, format @ 97..=100, rest @ ..] = words {
                words = rest;
                trailer = self.macro_header(*format, &mut words)?;
                if *enter == 106 {
                    set = Set::B;
                } else {
                    self.shift(Set::B, usize::from(*enter - 102), &mut words)?;
                }
            }
        }
        let mut next_check = data.len().saturating_sub(32);
        while !words.is_empty() {
            if words.len() <= next_check {
                if perf_counter() >= deadline {
                    return None;
                }
                next_check = words.len().saturating_sub(32);
            }
            if set != Set::C {
                if let Some(append) = append_tail(words) {
                    self.set_append(append);
                    break;
                }
            }
            let word = word(&mut words)?;
            match word {
                PAD => {
                    // The same word is an ordinary latch when data follows. In
                    // a suffix it is padding, including immediately before an
                    // append field. A Code C append may still carry its latch.
                    let run = words.iter().take_while(|&&w| w == PAD).count();
                    words = &words[run..];
                    if words.is_empty() {
                        break;
                    }
                    let append = if set == Set::C {
                        words.strip_prefix(&[101]).and_then(append_tail)
                    } else {
                        append_tail(words)
                    };
                    if let Some(append) = append {
                        self.set_append(append);
                        break;
                    }
                    let ends_in_c = (set == Set::C) ^ (run % 2 == 0);
                    set = if ends_in_c { Set::C } else { Set::B };
                }
                FNC1 => self.push(&[GS])?,
                FNC2 => self.read_eci(&mut words)?,
                // Outside the lead, FNC3 separates independently transmitted
                // message segments, not a scanner-data byte (BWIPP DotCode,
                // e5b1bc9e0ac9b7e963dcae295cd50d335aacbbe1, encA/B/C and encBIN).
                // Our one-record contract cannot express that instruction.
                FNC3 => return None,
                110 => {
                    let operand = word_in(&mut words, 64..=95)?;
                    self.push(&[operand + 64])?;
                }
                111 => {
                    let operand = word_in(&mut words, 0..=95)?;
                    self.push(&[operand + 160])?;
                }
                112 => set = self.binary(&mut words, deadline)?,
                _ => match (set, word) {
                    (Set::C, 101) | (Set::B, 102) | (Set::A, 102) => {
                        words.first()?; // A non-padding latch needs a following word.
                        set = if set == Set::A { Set::B } else { Set::A };
                    }
                    (Set::A, 96..=101) => self.shift(Set::B, usize::from(word - 95), &mut words)?,
                    (Set::B, 101) => self.shift(Set::A, 1, &mut words)?,
                    (Set::C, 102..=105) => self.shift(Set::B, usize::from(word - 101), &mut words)?,
                    (Set::A | Set::B, 103..=105) => {
                        self.shift(Set::C, usize::from(word - 101), &mut words)?;
                    }
                    _ => self.datum(set, word, &mut words)?,
                },
            }
        }
        self.push(trailer)?;
        (perf_counter() < deadline).then_some(())
    }

    fn push(&mut self, bytes: &[u8]) -> Option<()> {
        let end = self.byte_len + bytes.len();
        self.bytes.get_mut(self.byte_len..end)?.copy_from_slice(bytes);
        self.byte_len = end;
        Some(())
    }

    fn pair(&mut self, value: u16) -> Option<()> {
        if value > 99 {
            return None;
        }
        let value = value as u8;
        self.push(&[b'0' + value / 10, b'0' + value % 10])
    }

    fn datum(&mut self, set: Set, value: u16, words: &mut &[u16]) -> Option<()> {
        match (set, value) {
            (Set::A, 0..=63) | (Set::B, 0..=95) => self.push(&[value as u8 + 32]),
            (Set::A, 64..=95) => self.push(&[value as u8 - 64]),
            (Set::B, 96) => self.push(b"\r\n"),
            (Set::B, 97..=100) => self.push(&[b"\t\x1c\x1d\x1e"[usize::from(value - 97)]]),
            (Set::C, 100) => {
                self.push(b"17")?;
                for &date_pair in take(words, 3)? {
                    self.pair(date_pair)?;
                }
                self.push(b"10")
            }
            (Set::C, 0..=99) => self.pair(value),
            _ => None,
        }
    }

    fn shift(&mut self, set: Set, count: usize, words: &mut &[u16]) -> Option<()> {
        let mut shifted = take(words, count)?;
        while !shifted.is_empty() {
            match word(&mut shifted)? {
                FNC1 => self.push(&[GS])?,
                FNC2 => self.read_eci(&mut shifted)?,
                value => self.datum(set, value, &mut shifted)?,
            }
        }
        Some(())
    }

    fn macro_header(&mut self, format: u16, words: &mut &[u16]) -> Option<&'static [u8]> {
        let (digits, standard) = match format {
            97 => (*b"05", true),
            98 => (*b"06", true),
            99 => (*b"12", true),
            100 => ([word_in(words, 16..=25)? + 32, word_in(words, 16..=25)? + 32], false),
            _ => return None,
        };
        self.macro_format = Some(digits);
        self.push(b"[)>\x1e")?;
        self.push(&digits)?;
        if standard {
            self.push(&[GS])?;
            Some(b"\x1e\x04")
        } else {
            Some(b"\x04")
        }
    }

    fn add_eci(&mut self, assignment: u32) -> Option<()> {
        if assignment > MAX_ECI_ASSIGNMENT {
            return None;
        }
        *self.eci.get_mut(self.eci_len)? = Eci { offset: self.byte_len as u16, assignment };
        self.eci_len += 1;
        Some(())
    }

    fn read_eci(&mut self, words: &mut &[u16]) -> Option<()> {
        let lead = u32::from(word(words)?);
        let assignment = if lead < 40 {
            lead
        } else {
            let middle = u32::from(word(words)?);
            let low = u32::from(word(words)?);
            (lead - 40) * 12_769 + middle * 113 + low + 40
        };
        self.add_eci(assignment)
    }

    fn binary(&mut self, words: &mut &[u16], deadline: f64) -> Option<Set> {
        words.first()?; // The binary latch is never a pad.
        let mut eci_left = 0;
        let mut assignment = 0;
        let mut next_check = words.len().saturating_sub(32);
        loop {
            if words.len() <= next_check {
                if perf_counter() >= deadline {
                    return None;
                }
                next_check = words.len().saturating_sub(32);
            }
            let Some(&lead) = words.first() else {
                return (eci_left == 0).then_some(Set::A);
            };
            if lead >= 103 {
                if eci_left != 0 {
                    return None;
                }
                *words = &words[1..];
                match lead {
                    103..=108 => self.shift(Set::C, usize::from(lead - 101), words)?,
                    109 => return Some(Set::A), // Also the first terminal pad in X.
                    110 | 111 => {
                        words.first()?;
                        return Some(if lead == 110 { Set::B } else { Set::C });
                    }
                    112 => return None, // Binary symbol separation, then latch C.
                    _ => unreachable!(), // Validated at entry.
                }
                continue;
            }
            let size = words.iter().take(6).take_while(|&&w| w < 103).count();
            if size < 2 {
                return None; // A partial group has 2–5 words for 1–4 values.
            }
            let mut number = take(words, size)?.iter().fold(0u64, |n, &w| n * 103 + u64::from(w));
            let mut values = [0u16; 5];
            let values = &mut values[..size - 1];
            for value in values.iter_mut().rev() {
                *value = (number % 259) as u16;
                number /= 259;
            }
            if number != 0 {
                return None; // Unused radix space: the group must fit exactly.
            }
            for &value in values.iter() {
                if eci_left != 0 {
                    if value > 255 {
                        return None;
                    }
                    assignment = 256 * assignment + u32::from(value);
                    eci_left -= 1;
                    if eci_left == 0 {
                        self.add_eci(assignment)?;
                    }
                } else if value >= 256 {
                    eci_left = value - 255;
                    assignment = 0;
                } else {
                    self.push(&[value as u8])?;
                }
            }
        }
    }

    fn set_append(&mut self, (index, count): (u8, u8)) {
        self.sequence_index = Some(index);
        self.sequence_count = Some(count);
    }

    /// None is the unchanged deadline expiring; false is only unavailable text.
    pub(crate) fn write_text(&self, text: &mut String, deadline: f64) -> Option<bool> {
        text.clear();
        let projected = self.project_text(text, deadline);
        if projected != Some(true) {
            text.clear();
        }
        projected
    }

    fn project_text(&self, text: &mut String, deadline: f64) -> Option<bool> {
        let mut offset = 0;
        let mut assignment = None;
        let mut available = true;
        for (i, control) in self.eci().iter().enumerate() {
            if i % 32 == 0 && perf_counter() >= deadline {
                return None;
            }
            let end = usize::from(control.offset);
            if !write_segment(&self.bytes[offset..end], assignment, text, deadline)? {
                available = false;
                break;
            }
            assignment = Some(control.assignment);
            offset = end;
        }
        if available {
            available = write_segment(&self.bytes()[offset..], assignment, text, deadline)?;
        }
        debug_assert!(text.len() <= MAX_TEXT_BYTES);
        (perf_counter() < deadline).then_some(available)
    }
}

fn take<'a>(words: &mut &'a [u16], n: usize) -> Option<&'a [u16]> {
    let taken = words.get(..n)?;
    *words = &words[n..];
    Some(taken)
}

fn word(words: &mut &[u16]) -> Option<u16> {
    let (&first, rest) = words.split_first()?;
    *words = rest;
    Some(first)
}

fn word_in(words: &mut &[u16], range: std::ops::RangeInclusive<u16>) -> Option<u8> {
    let word = word(words)?;
    range.contains(&word).then_some(word as u8)
}

fn append_tail(words: &[u16]) -> Option<(u8, u8)> {
    let [index, count, FNC2, padding @ ..] = words else {
        return None;
    };
    fn part(word: u16) -> Option<u8> {
        match word {
            17..=25 => Some((word - 16) as u8),
            33..=58 => Some((word - 23) as u8),
            _ => None,
        }
    }
    let (index, count) = (part(*index)?, part(*count)?);
    (count >= 2 && index <= count && padding.iter().all(|&w| w == PAD)).then_some((index, count))
}

fn write_segment(bytes: &[u8], assignment: Option<u32>, text: &mut String, deadline: f64) -> Option<bool> {
    if bytes.is_empty() {
        return Some(true);
    }
    match assignment {
        None if bytes.is_ascii() => {
            // SAFETY: All ASCII bytes are valid UTF-8.
            text.push_str(unsafe { std::str::from_utf8_unchecked(bytes) });
        }
        Some(3) => {
            for chunk in bytes.chunks(128) {
                if perf_counter() >= deadline {
                    return None;
                }
                for &byte in chunk {
                    text.push(char::from(byte));
                }
            }
        }
        Some(26) => match std::str::from_utf8(bytes) {
            Ok(segment) => text.push_str(segment),
            Err(_) => return Some(false),
        },
        _ => return Some(false),
    }
    Some(true)
}

#[cfg(test)]
mod tests;
