// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

//! Parse the supported Han Xin message grammar without interpreting excluded modes.
//!
//! Writer locators below refer to the following source versions:
//! - https://github.com/bwipp/postscriptbarcode/blob/3f2f6f316c6647411614caf34ce2893725f553eb/src/hanxin.ps.src
//! - https://github.com/zint/zint/blob/4896136bdbebb1a0908a5cc419513efa5bf4bf70/backend/hanxin.c

use super::{MAX_BYTES, MAX_ECI};
use crate::clock::perf_counter;
use crate::datamatrix::tables::{dm_byte_pair, dm_gb18030_quad, dm_single_byte};
use crate::qr::tables::{qr_gb2312, qr_sjis};

#[derive(Clone, Copy, Debug, Default)]
pub(crate) struct Eci {
    pub(crate) offset: u16,
    pub(crate) assignment: u32,
}

/// Counted immutable-on-commit facts; native provenance is only needed during text projection.
#[derive(Debug)]
pub(crate) struct Payload {
    bytes: Box<[u8]>,
    controls: Box<[Eci]>,
    len: usize,
    control_count: usize,
    gs1: bool,
}

impl Payload {
    pub(crate) fn new() -> Self {
        Self { bytes: vec![0; MAX_BYTES].into_boxed_slice(),
            controls: vec![Eci::default(); MAX_ECI].into_boxed_slice(), len: 0, control_count: 0, gs1: false }
    }

    pub(crate) fn clear(&mut self) {
        self.len = 0;
        self.control_count = 0;
        self.gs1 = false;
    }

    pub(crate) fn bytes(&self) -> &[u8] { &self.bytes[..self.len] }
    pub(crate) fn eci(&self) -> &[Eci] { &self.controls[..self.control_count] }
    pub(crate) fn gs1(&self) -> bool { self.gs1 }

    pub(crate) fn copy_from(&mut self, other: &Self) {
        self.len = other.len;
        self.control_count = other.control_count;
        self.gs1 = other.gs1;
        self.bytes[..self.len].copy_from_slice(other.bytes());
        self.controls[..self.control_count].copy_from_slice(other.eci());
    }

    fn append(&mut self, bytes: &[u8]) -> Option<()> {
        let end = self.len + bytes.len();
        self.bytes.get_mut(self.len..end)?.copy_from_slice(bytes);
        self.len = end;
        Some(())
    }

    fn eci_control(&mut self, assignment: u32) -> Option<()> {
        *self.controls.get_mut(self.control_count)? = Eci { offset: self.len as u16, assignment };
        self.control_count += 1;
        Some(())
    }
}

struct Bits<'a> {
    bytes: &'a [u8],
    at: usize,
    deadline: f64,
}

impl Bits<'_> {
    fn remaining(&self) -> usize { self.bytes.len() * 8 - self.at }

    fn word(&self, width: usize) -> Option<u32> {
        if width > self.remaining() { return None; }
        let mut left = width;
        let mut at = self.at;
        let mut out = 0;
        while left > 0 {
            let start = at & 7;
            let take = left.min(8 - start);
            let value = u32::from(self.bytes[at >> 3]) >> (8 - start - take);
            out = out << take | value & ((1 << take) - 1);
            at += take;
            left -= take;
        }
        Some(out)
    }

    fn take(&mut self, width: usize) -> Option<u32> {
        let word = self.word(width)?;
        let next = self.at + width;
        if self.at >> 8 != next >> 8 && perf_counter() >= self.deadline { return None; }
        self.at = next;
        Some(word)
    }

    fn zero_tail(&self) -> bool {
        let partial = self.at.div_ceil(8) * 8 - self.at;
        self.word(partial) == Some(0) && self.bytes[self.at.div_ceil(8)..].iter().all(|&b| b == 0)
    }
}

/// The temporary markers partition only untagged spans (exact bytes never depend on charset).
/// Tagging by byte rather than mode lets one ECI span cross ordinary mode boundaries.
pub(crate) struct Parser {
    native: Box<[bool]>,
}

impl Parser {
    pub(crate) fn new() -> Self { Self { native: vec![false; MAX_BYTES].into_boxed_slice() } }

    pub(crate) fn parse(&mut self, out: &mut Payload, text: &mut String, data: &[u8],
        deadline: f64) -> Option<bool> {
        out.clear();
        text.clear();
        let mut bits = Bits { bytes: data, at: 0, deadline };
        if perf_counter() >= deadline { return None; }
        // BWIPP 3f2f6f3 src/hanxin.ps.src: `gs1pre`, `gs1post`, `fnc1first`,
        // `emit`; the wrapper emits no bytes and may contain an empty message.
        out.gs1 = bits.word(8) == Some(0xe1);
        if out.gs1 { bits.take(8)?; }
        loop {
            if out.gs1 && bits.word(8) == Some(0xff) {
                bits.take(8)?;
                if !bits.zero_tail() { return None; }
                break;
            }
            // BWIPP 3f2f6f3 `terminate` and `Expand the message bits`;
            // Zint 4896136 `hanxin` zero-initializes datastream. Barry accepts
            // only all-zero tail after a complete mode / GS1 closer, never a prefix.
            if bits.remaining() < 4 || bits.word(4) == Some(0) {
                if out.gs1 || !bits.zero_tail() || (out.len == 0 && out.control_count == 0) {
                    return None;
                }
                break;
            }
            let start = out.len;
            // BWIPP 3f2f6f3 `hanxin.ind`, `addeci`; Zint 4896136 `hx_calculate_binary`.
            // These are the only admitted modes. Reject the entire candidate for
            // everything else, including adaptive Unicode and compacted URI.
            let mode = bits.take(4)?;
            match mode {
                1 => numeric(&mut bits, out)?,
                2 => text_mode(&mut bits, out)?,
                3 => binary(&mut bits, out)?,
                4 | 5 => common_chinese(&mut bits, out, mode == 4)?,
                6 => gb_pair(&mut bits, out)?,
                7 => gb_quad(&mut bits, out)?,
                8 if !out.gs1 => out.eci_control(eci(&mut bits)?)?,
                _ => return None,
            }
            self.native[start..out.len].fill(matches!(mode, 4..=7));
        }
        let projected = self.project(out, text, deadline);
        if !projected { text.clear(); }
        (perf_counter() < deadline).then_some(projected)
    }

    fn project(&self, out: &Payload, text: &mut String, deadline: f64) -> bool {
        let mut start = 0;
        let mut assignment = None;
        let end = Eci { offset: out.len as u16, assignment: 0 };
        for control in out.eci().iter().chain(std::iter::once(&end)) {
            let offset = usize::from(control.offset);
            if offset != start {
                let bytes = &out.bytes()[start..offset];
                if let Some(assignment) = assignment {
                    if !append_text(text, bytes, assignment, deadline) { return false; }
                } else {
                    // Zint 4896136 `hanxin`: raw DATA_MODE has no charset
                    // declaration, while native regions carry GB18030 octets.
                    // Barry projects untagged raw octets only when ASCII.
                    let mut at = start;
                    while at < offset {
                        let native = self.native[at];
                        let tail = &self.native[at..offset];
                        let next = at + tail.iter().position(|&b| b != native).unwrap_or(tail.len());
                        let bytes = &out.bytes()[at..next];
                        if !append_text(text, bytes, if native { 32 } else { 27 }, deadline) { return false; }
                        at = next;
                    }
                }
            }
            start = offset;
            assignment = Some(control.assignment);
        }
        true
    }
}

fn numeric(bits: &mut Bits<'_>, out: &mut Payload) -> Option<()> {
    // BWIPP 3f2f6f3 `terminate`, `hanxin.fnc1ext`, `emit` and GS1 tests
    // (adjacent/trailing separators): the previous digit group is full until
    // the terminator says otherwise; the separator is a whole group, not a digit.
    let start = out.len;
    let mut pending = None;
    loop {
        let token = bits.take(10)?;
        if let 1021..=1023 = token {
            if let Some(value) = pending { digits(out, value, (token - 1020) as usize)?; }
            else if token != 1023 || start == out.len { return None; }
            return Some(());
        }
        if let Some(value) = pending.take() { digits(out, value, 3)?; }
        match token {
            0..=999 => pending = Some(token),
            1000 if out.gs1 => out.append(&[0x1d])?,
            _ => return None,
        }
    }
}

fn digits(out: &mut Payload, value: u32, width: usize) -> Option<()> {
    const DECIMAL_LIMITS: [u32; 3] = [10, 100, 1000];
    if value >= DECIMAL_LIMITS[width - 1] { return None; }
    let bytes = [b'0' + (value / 100) as u8, b'0' + (value / 10 % 10) as u8, b'0' + (value % 10) as u8];
    out.append(&bytes[3 - width..])
}

fn text_mode(bits: &mut Bits<'_>, out: &mut Payload) -> Option<()> {
    // BWIPP 3f2f6f3 `hanxin.t1val`/`t2val`, `emit` and `terminate`.
    const T1: &[u8; 62] = b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";
    const T2_PRINT: &[u8; 33] = b" !\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~";
    let start = out.len;
    let mut shifted = false;
    loop {
        let value = bits.take(6)? as usize;
        if value == 63 { return (out.len != start).then_some(()); }
        if value == 62 { shifted = !shifted; continue; }
        let byte = if !shifted { T1[value] } else if value < 28 { value as u8 }
            else if value == 61 { 127 } else { T2_PRINT[value - 28] };
        out.append(&[byte])?;
    }
}

fn binary(bits: &mut Bits<'_>, out: &mut Payload) -> Option<()> {
    // BWIPP 3f2f6f3 `enter` and `emit`: 13-bit byte count followed by raw octets.
    let count = bits.take(13)? as usize;
    if count == 0 || count > bits.remaining() / 8 || out.len + count > MAX_BYTES { return None; }
    let end = out.len + count;
    for value in &mut out.bytes[out.len..end] { *value = bits.take(8)? as u8; }
    out.len = end;
    Some(())
}

fn common_chinese(bits: &mut Bits<'_>, out: &mut Payload, mut region_one: bool) -> Option<()> {
    // Invert BWIPP 3f2f6f3 `r1val`, `r2val`, `emit` and `terminate`; Zint
    // 4896136 `hx_calculate_binary` confirms 4094 switches regions directly.
    let mut start = out.len;
    loop {
        let word = bits.take(12)? as u16;
        let pair = match (region_one, word) {
            (_, 4095) => return (start != out.len).then_some(()),
            (_, 4094) if start != out.len => { region_one = !region_one; start = out.len; continue; }
            (true, 0..=3759) => [0xb0 + (word / 94) as u8, 0xa1 + (word % 94) as u8],
            (true, 3760..=4041) => [0xa1 + ((word - 3760) / 94) as u8, 0xa1 + ((word - 3760) % 94) as u8],
            (true, 4042..=4073) => [0xa8, 0xa1 + (word - 4042) as u8],
            (false, 0..=3007) => [0xd8 + (word / 94) as u8, 0xa1 + (word % 94) as u8],
            _ => return None,
        };
        out.append(&pair)?;
    }
}

fn gb_pair(bits: &mut Bits<'_>, out: &mut Payload) -> Option<()> {
    // Invert BWIPP 3f2f6f3 `dval`; `termlen` and Zint `hx_calculate_binary`
    // give a 15-bit terminator, not 12 bits. The second-byte interval skips 0x7f.
    let start = out.len;
    loop {
        let word = bits.take(15)? as u16;
        if word == 32767 { return (start != out.len).then_some(()); }
        if word >= 126 * 190 { return None; }
        let col = (word % 190) as u8;
        out.append(&[0x81 + (word / 190) as u8, 0x40 + col + u8::from(col >= 63)])?;
    }
}

fn gb_quad(bits: &mut Bits<'_>, out: &mut Payload) -> Option<()> {
    // Invert BWIPP 3f2f6f3 `fval`; `enter`/`emit` restart mode per four-byte character.
    let word = bits.take(21)?;
    if word >= 126 * 10 * 126 * 10 { return None; }
    out.append(&[0x81 + (word / 12_600) as u8, 0x30 + (word / 1260 % 10) as u8,
        0x81 + (word / 10 % 126) as u8, 0x30 + (word % 10) as u8])
}

fn eci(bits: &mut Bits<'_>) -> Option<u32> {
    // BWIPP 3f2f6f3 `addeci` and `tests/ps_tests/hanxin.ps.test` ECI boundary
    // controls: shortest encoding and range 000000..999999, not DotCode's bound.
    let first = bits.take(8)?;
    let value = match first {
        0..=127 => first,
        128..=191 => {
            let value = ((first & 63) << 8) | bits.take(8)?;
            if value < 128 { return None; }
            value
        }
        192..=223 => {
            let value = ((first & 31) << 16) | bits.take(16)?;
            if value < 16384 { return None; }
            value
        }
        _ => return None,
    };
    (value <= 999_999).then_some(value)
}

fn append_text(text: &mut String, bytes: &[u8], assignment: u32, deadline: f64) -> bool {
    // Assignment-to-codec facts: Zint 4896136 docs/manual.pmd, section ECI;
    // immutable mapping provenance: project/docs/licensing.md (packed Python
    // standard-codec DM/QR tables). Invalid or unmapped input has no projection.
    // UTF-8/16/32 scalar validity follows Unicode, chapter 3, D90–D92
    // (https://www.unicode.org/versions/Unicode17.0.0/core-spec/chapter-3/).
    if perf_counter() >= deadline { return false; }
    match assignment {
        26 => return std::str::from_utf8(bytes).is_ok_and(|s| { text.push_str(s); true }),
        27 => return bytes.is_ascii() && std::str::from_utf8(bytes).is_ok_and(|s| { text.push_str(s); true }),
        25 | 33 => {
            let (words, tail) = bytes.as_chunks::<2>();
            if !tail.is_empty() { return false; }
            for ch in char::decode_utf16(words.iter().map(|&x| if assignment == 25 {
                u16::from_be_bytes(x)
            } else { u16::from_le_bytes(x) })) {
                let Ok(ch) = ch else { return false; };
                text.push(ch);
            }
            return true;
        }
        34 | 35 => {
            let (words, tail) = bytes.as_chunks::<4>();
            if !tail.is_empty() { return false; }
            for &word in words {
                let value = if assignment == 34 { u32::from_be_bytes(word) } else { u32::from_le_bytes(word) };
                let Some(ch) = char::from_u32(value) else { return false; };
                text.push(ch);
            }
            return true;
        }
        0..=13 | 15..=18 | 20..=24 | 28..=32 | 170 => {}
        _ => return false,
    };
    let mut bytes = bytes;
    while let Some((&a, tail)) = bytes.split_first() {
        bytes = tail;
        let a = i64::from(a);
        let assignment = i64::from(assignment);
        let cp = match assignment {
            1 | 3 => a,
            170 => {
                if a >= 128 || matches!(a, 35 | 36 | 64 | 91..=94 | 96 | 123..=126) { return false; }
                a
            }
            20 if a >= 128 => {
                if (161..=223).contains(&a) { 65377 + a - 161 }
                else {
                    let Some((&b, tail)) = bytes.split_first() else { return false; };
                    let b = i64::from(b);
                    bytes = tail;
                    let lead = match a { 129..=159 => a - 129, 224..=239 => a - 224 + 31, _ => return false };
                    if !(64..=252).contains(&b) { return false; }
                    qr_sjis(lead * 189 + b - 64)
                }
            }
            29 if a >= 128 => {
                let Some((&b, tail)) = bytes.split_first() else { return false; };
                let b = i64::from(b);
                bytes = tail;
                if !(161..=247).contains(&a) || !(161..=254).contains(&b) { return false; }
                qr_gb2312((a - 161) * 94 + b - 161)
            }
            28..=32 if a >= 128 => {
                let Some((&b, tail)) = bytes.split_first() else { return false; };
                let b = i64::from(b);
                bytes = tail;
                if assignment == 32 && (48..=57).contains(&b) {
                    let Some((&[c, d], tail)) = bytes.split_first_chunk::<2>() else { return false; };
                    bytes = tail;
                    dm_gb18030_quad(a, b, i64::from(c), i64::from(d))
                } else { dm_byte_pair(assignment, a, b) }
            }
            20 | 28..=32 => a,
            _ => dm_single_byte(assignment, a),
        };
        let Some(ch) = char::from_u32(cp as u32) else { return false; };
        text.push(ch);
    }
    true
}

#[cfg(test)]
mod tests;
