// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

//! Expanded data fields (ISO/IEC 24724:2011 §7.2.5 and Tables 10–13).
//! General-purpose compaction is shared with ISO/IEC 24723:2010 §5.4.

const GS: u8 = 0x1d;
// Internal token, never emitted as ASCII or UTF-8. GS1 Barcode Engine
// cc.c at 289c8995 documents the Composite-only encodations in procALNU/procISO.
pub(super) const SYMBOL_SEPARATOR: u8 = 0xfd;
// The largest primary is 77 bytes (§4.2.d): AI 01, AI 392x, and up to 57
// general-purpose characters in the remaining 202 of the 252 data bits.
const EXPANDED_BYTES: usize = 77;

#[derive(Clone, Copy)]
enum Source<'a> {
    Words(&'a [u16]),
    Bytes(&'a [u8]),
}

/// MSB-first view, without repacking words or including bits beyond the declared end.
#[derive(Clone, Copy)]
pub(super) struct Bits<'a> {
    source: Source<'a>,
    offset: usize,
    end: usize,
}

impl<'a> Bits<'a> {
    fn from_words(words: &'a [u16]) -> Option<Self> {
        if !(3..=21).contains(&words.len()) || words.iter().any(|&word| word > 0xfff) {
            return None;
        }
        Some(Self { source: Source::Words(words), offset: 0, end: words.len() * 12 })
    }

    pub(super) fn from_bytes(bytes: &'a [u8], bit_len: usize) -> Option<Self> {
        (bit_len.div_ceil(8) <= bytes.len()).then_some(Self {
            source: Source::Bytes(bytes),
            offset: 0,
            end: bit_len,
        })
    }

    pub(super) fn remaining(&self) -> usize {
        self.end - self.offset
    }

    pub(super) fn peek(&self, width: usize) -> Option<u32> {
        let mut cursor = *self;
        cursor.read(width)
    }

    pub(super) fn read(&mut self, width: usize) -> Option<u32> {
        if width > 32 || width > self.remaining() {
            return None;
        }
        let limit = self.offset + width;
        let mut value = 0;
        while self.offset < limit {
            let (chunk, size) = match self.source {
                Source::Words(words) => (u32::from(words[self.offset / 12]), 12),
                Source::Bytes(bytes) => (u32::from(bytes[self.offset / 8]), 8),
            };
            let available = size - self.offset % size;
            let take = available.min(limit - self.offset);
            value = (value << take) | ((chunk >> (available - take)) & ((1 << take) - 1));
            self.offset += take;
        }
        Some(value)
    }

    fn is_padding(mut self, mode: GeneralMode) -> bool {
        if mode == GeneralMode::Numeric {
            let width = self.remaining().min(4);
            if self.read(width) != Some(0) {
                return false;
            }
        }
        while self.remaining() != 0 {
            let width = self.remaining().min(5);
            // The final 00100 latch may be truncated on its right.
            if self.read(width) != Some(0b00100 >> (5 - width)) {
                return false;
            }
        }
        true
    }
}

/// Counted, fixed-capacity ASCII/control-byte output. No partial writes on overflow.
pub(super) struct Output<const N: usize> {
    data: [u8; N],
    len: usize,
}

impl<const N: usize> Output<N> {
    pub(super) fn new() -> Self {
        Self { data: [0; N], len: 0 }
    }

    pub(super) fn bytes(&self) -> &[u8] {
        &self.data[..self.len]
    }

    pub(super) fn push(&mut self, byte: u8) -> Option<()> {
        *self.data.get_mut(self.len)? = byte;
        self.len += 1;
        Some(())
    }

    pub(super) fn extend(&mut self, bytes: &[u8]) -> Option<()> {
        let end = self.len.checked_add(bytes.len())?;
        self.data.get_mut(self.len..end)?.copy_from_slice(bytes);
        self.len = end;
        Some(())
    }

    /// Publish only the initialized prefix written by a bounded producer.
    pub(super) fn append_with(&mut self, write: impl FnOnce(&mut [u8]) -> Option<usize>) -> Option<()> {
        let remaining = &mut self.data[self.len..];
        let added = write(remaining)?;
        if added > remaining.len() { return None; }
        self.len += added;
        Some(())
    }

    pub(super) fn decimal(&mut self, width: usize, mut value: u32) -> Option<()> {
        const LIMITS: [u64; 11] = [
            1, 10, 100, 1_000, 10_000, 100_000, 1_000_000, 10_000_000, 100_000_000,
            1_000_000_000, 10_000_000_000,
        ];
        if u64::from(value) >= *LIMITS.get(width)? {
            return None;
        }
        let end = self.len.checked_add(width)?;
        for digit in self.data.get_mut(self.len..end)?.iter_mut().rev() {
            *digit = b'0' + (value % 10) as u8;
            value /= 10;
        }
        self.len = end;
        Some(())
    }
}

#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) enum GeneralMode {
    Numeric,
    Alphanumeric,
    Iso646,
}

/// Decoder cursor for the general-purpose field, independent of the compression
/// header and of the interpretation of FNC1 by each caller.
pub(super) struct General {
    mode: GeneralMode,
    composite: bool,
    pending: Option<u8>, // Second character from a Numeric pair.
}

impl General {
    pub(super) fn new(mode: GeneralMode) -> Self {
        Self { mode, composite: false, pending: None }
    }

    pub(super) fn new_composite(mode: GeneralMode) -> Self {
        Self { mode, composite: true, pending: None }
    }

    /// Some(Some(byte)) emits ASCII (FNC1 is GS) or the Composite-only
    /// symbol-separator token. Some(None) consumes legal end padding; None
    /// is malformed. Numeric digit+FNC1 immediately before padding is the
    /// seven-bit odd-digit terminator, not a separator.
    pub(super) fn next(&mut self, bits: &mut Bits<'_>) -> Option<Option<u8>> {
        use GeneralMode::{Alphanumeric, Iso646, Numeric};

        if let Some(byte) = self.pending.take() {
            return Some(Some(byte));
        }
        let start = *bits;
        let start_mode = self.mode;
        loop {
            let byte = match self.mode {
                Numeric => {
                    let remaining = bits.remaining();
                    if remaining < 4 {
                        break;
                    }
                    if remaining < 7 {
                        // At most six bits remain: a digit+1 in four bits,
                        // followed by zero, one or two zero filler bits.
                        let digit = bits.read(4)?;
                        if digit == 0 {
                            break;
                        }
                        if digit > 10 || bits.read(remaining - 4)? != 0 {
                            return None;
                        }
                        b'0' + digit as u8 - 1
                    } else {
                        let code = bits.peek(7)?;
                        if code < 8 {
                            bits.offset += 4;
                            self.mode = Alphanumeric;
                            continue;
                        }
                        bits.offset += 7;
                        let pair = code - 8;
                        let first = pair / 11;
                        let second = pair % 11;
                        if second != 10 || !bits.is_padding(Numeric) {
                            self.pending = Some(numeric_byte(second));
                        }
                        numeric_byte(first)
                    }
                }
                Alphanumeric | Iso646 => {
                    if bits.remaining() < 5 {
                        break;
                    }
                    match bits.peek(5)? {
                        0..=3 => {
                            bits.offset += 3;
                            self.mode = Numeric;
                            continue;
                        }
                        4 => {
                            bits.offset += 5;
                            self.mode = if self.mode == Alphanumeric { Iso646 } else { Alphanumeric };
                            continue;
                        }
                        digit @ 5..=14 => {
                            bits.offset += 5;
                            digit as u8 + 43
                        }
                        15 => {
                            bits.offset += 5;
                            self.mode = Numeric;
                            GS
                        }
                        _ if self.mode == Alphanumeric => match bits.read(6)? {
                            value @ 32..=57 => value as u8 + 33,
                            value @ 58..=62 => b"*,-./"[(value - 58) as usize],
                            63 if self.composite => {
                                self.mode = Numeric;
                                SYMBOL_SEPARATOR
                            }
                            _ => return None,
                        },
                        16..=28 => match bits.read(7)? {
                            value @ 64..=89 => value as u8 + 1,
                            value @ 90..=115 => value as u8 + 7,
                            _ => return None,
                        },
                        _ => match bits.read(8)? {
                            value @ 232..=252 => b"!\"%&'()*+,-./:;<=>?_ "[(value - 232) as usize],
                            253 if self.composite => {
                                self.mode = Numeric;
                                SYMBOL_SEPARATOR
                            }
                            _ => return None,
                        },
                    }
                }
            };
            return Some(Some(byte));
        }
        // A latch at the end of the stream is only legal as part of padding.
        // Check from the last character boundary, not the mode it latched to.
        if !start.is_padding(start_mode) {
            return None;
        }
        bits.offset = bits.end;
        Some(None)
    }
}

fn numeric_byte(value: u32) -> u8 {
    if value == 10 { GS } else { b'0' + value as u8 }
}

pub(super) struct ExpandedPayload {
    pub(super) linked: bool,
    data: Output<EXPANDED_BYTES>,
}

impl ExpandedPayload {
    pub(super) fn bytes(&self) -> &[u8] {
        self.data.bytes()
    }
}

#[derive(Clone, Copy)]
enum Method {
    Any,
    Gtin,
    Weight(bool), // Pounds rather than kilograms.
    Price(bool), // Includes a currency code.
    WeightDate(u8),
}

fn method(bits: &mut Bits<'_>) -> Option<Method> {
    if bits.read(1)? == 1 {
        return Some(Method::Gtin);
    }
    if bits.read(1)? == 0 {
        return Some(Method::Any);
    }
    Some(match bits.read(2)? {
        0 => Method::Weight(false),
        1 => Method::Weight(true),
        2 => Method::Price(bits.read(1)? != 0),
        _ => Method::WeightDate(bits.read(3)? as u8),
    })
}

fn compressed_gtin(bits: &mut Bits<'_>, mut digits: u64) -> Option<[u8; 16]> {
    if digits > 9 {
        return None;
    }
    for _ in 0..4 {
        let group = bits.read(10)?;
        if group > 999 {
            return None;
        }
        digits = 1000 * digits + u64::from(group);
    }
    super::gtin(digits)
}

/// Append a compressed YYMMDD. Day 00 is representable; the enclosing method
/// decides whether it accepts a sentinel for no date.
pub(super) fn date<const N: usize>(out: &mut Output<N>, value: u32) -> Option<()> {
    if value >= 38_400 {
        return None;
    }
    let month_day = value % 384;
    out.decimal(6, 10_000 * (value / 384) + 100 * (1 + month_day / 32) + month_day % 32)
}

/// Words in reading order, excluding the check character. The caller verifies
/// finder order and the independent symbol checksum before passing them here.
pub(super) fn expanded(words: &[u16]) -> Option<ExpandedPayload> {
    let mut bits = Bits::from_words(words)?;
    let linked = bits.read(1)? != 0;
    let method = method(&mut bits)?;
    let characters = words.len() + 1;
    let minimum = match method {
        Method::Any => 4,
        Method::Gtin => 5,
        Method::Price(false) => 6,
        Method::Price(true) => 7,
        Method::Weight(_) if characters == 6 => 6,
        Method::WeightDate(_) if characters == 8 => 8,
        _ => return None,
    };
    if characters < minimum {
        return None;
    }
    if matches!(method, Method::Any | Method::Gtin | Method::Price(_)) {
        let size_flags = ((characters & 1) << 1) | usize::from(characters > 14);
        if bits.read(2)? as usize != size_flags {
            return None;
        }
    }

    let mut data = Output::new();
    if !matches!(method, Method::Any) {
        let leading = if matches!(method, Method::Gtin) { u64::from(bits.read(4)?) } else { 9 };
        data.extend(&compressed_gtin(&mut bits, leading)?)?;
    }
    match method {
        Method::Weight(pounds) => {
            let weight = bits.read(15)?;
            let (ai, weight) = if !pounds {
                (b"3103", weight)
            } else if weight < 10_000 {
                (b"3202", weight)
            } else {
                (b"3203", weight - 10_000)
            };
            data.extend(ai)?;
            data.decimal(6, weight)?;
        }
        Method::WeightDate(code) => {
            data.extend(if code & 1 == 0 { b"310" } else { b"320" })?;
            let weight = bits.read(20)?;
            data.decimal(1, weight / 100_000)?;
            data.decimal(6, weight % 100_000)?;
            let value = bits.read(16)?;
            if value != 38_400 {
                data.decimal(2, u32::from(11 + (code & 6)))?;
                date(&mut data, value)?;
            }
        }
        Method::Any | Method::Gtin | Method::Price(_) => {
            if let Method::Price(currency) = method {
                data.extend(if currency { b"393" } else { b"392" })?;
                data.decimal(1, bits.read(2)?)?;
                if currency {
                    data.decimal(3, bits.read(10)?)?;
                }
            }
            let general_start = data.len;
            let mut general = General::new(GeneralMode::Numeric);
            while let Some(byte) = general.next(&mut bits)? {
                data.push(byte)?;
            }
            // ISO/IEC 24724 §9: an FNC1 in final position is not transmitted.
            if data.bytes().last() == Some(&GS) {
                data.len -= 1;
            }
            let general = &data.bytes()[general_start..];
            let mut fields = general.split(|&byte| byte == GS);
            let first = fields.next()?;
            match method {
                // The amount part of AI 392x or 393x is an implied, nonempty
                // sequence of at most fifteen digits before the next element.
                Method::Price(_) if !(1..=15).contains(&first.len())
                    || !first.iter().all(u8::is_ascii_digit) => return None,
                Method::Any if !element_prefix(first) => return None,
                Method::Gtin if !general.is_empty() && !element_prefix(first) => return None,
                _ => {}
            }
            if !fields.all(element_prefix) {
                return None;
            }
        }
    }
    (bits.remaining() == 0).then_some(ExpandedPayload { linked, data })
}

fn element_prefix(bytes: &[u8]) -> bool {
    // An element starts with at least two AI digits and has at least one byte
    // of value. No AI registry is needed to preserve the transmitted sequence.
    bytes.len() >= 3 && bytes[0].is_ascii_digit() && bytes[1].is_ascii_digit()
}

#[cfg(test)]
mod tests {
    use super::*;

    // The spaces in literal vectors delimit fields or individual codes, not words.
    fn packed(literal: &str, width: usize) -> (Vec<u16>, usize) {
        let mut out = Vec::new();
        let mut len = 0;
        for byte in literal.bytes().filter(|byte| !byte.is_ascii_whitespace()) {
            assert!(matches!(byte, b'0' | b'1'));
            if len % width == 0 {
                out.push(0);
            }
            *out.last_mut().unwrap() |= u16::from(byte - b'0') << (width - 1 - len % width);
            len += 1;
        }
        (out, len)
    }

    fn words(literal: &str) -> Vec<u16> {
        let (words, len) = packed(literal, 12);
        assert_eq!(len % 12, 0);
        words
    }

    fn gp(literal: &str, mode: GeneralMode) -> Option<Vec<u8>> {
        let (packed, len) = packed(literal, 8);
        let bytes: Vec<u8> = packed.into_iter().map(|word| word as u8).collect();
        let mut bits = Bits::from_bytes(&bytes, len)?;
        let mut general = General::new(mode);
        let mut out = Vec::new();
        while let Some(byte) = general.next(&mut bits)? {
            out.push(byte);
        }
        assert_eq!(bits.remaining(), 0);
        Some(out)
    }

    fn check(words: &[u16], linked: bool, expected: &[u8]) {
        let out = expanded(words).unwrap_or_else(|| panic!("rejected literal vector for {expected:?}"));
        assert_eq!(out.linked, linked);
        assert_eq!(out.bytes(), expected);
    }

    // ISO/IEC 24724 Annex F.3 and the GTIN example in §7.2.5.4.1.
    const GTIN_GROUPS: &str = "0000000001 0011101010 1000110111 1101111010";

    #[test]
    fn unrestricted_and_gtin_headers() {
        check(&[19, 673, 16], false, b"1012A");
        check(&words(&format!("0 1 10 0000 {GTIN_GROUPS}")), false, b"0100012345678905");
        check(
            &words(&format!("1 1 10 0000 {GTIN_GROUPS} 0010011 0001000 0000 100000")),
            true,
            b"01000123456789051000A",
        );
        // The encoded separator follows a numeric pair in one literal and
        // an alphanumeric code in the other; neither is a printable escape.
        check(
            &words("0 00 10 0010011 0010110 1111000 0010011 0000 00100 00100 0"),
            false,
            b"1013\x1d210",
        );
        check(
            &words("0 00 10 0010011 0000 100000 01111 0011111 0001000 0000 001"),
            false,
            b"10A\x1d2100",
        );
        check(
            &words("0 00 00 0010011 0000 100000 01111 0000 00100"),
            false,
            b"10A",
        );
    }

    #[test]
    fn fixed_measure_headers() {
        for (header, measures, expected) in [
            ("0100", "111111111111111", b"01900123456789083103032767"),
            ("0101", "000000010011100", b"01900123456789083202000156"),
            ("0101", "010011100010000", b"01900123456789083203000000"),
            ("0101", "111111111111111", b"01900123456789083203022767"),
        ] {
            check(&words(&format!("0 {header} {GTIN_GROUPS} {measures}")), false, expected);
        }
    }

    #[test]
    fn measure_and_date_headers() {
        for (header, expected) in [
            ("0111000", b"0190012345678908310301223311991231"),
            ("0111001", b"0190012345678908320301223311991231"),
            ("0111010", b"0190012345678908310301223313991231"),
            ("0111011", b"0190012345678908320301223313991231"),
            ("0111100", b"0190012345678908310301223315991231"),
            ("0111101", b"0190012345678908320301223315991231"),
            ("0111110", b"0190012345678908310301223317991231"),
            ("0111111", b"0190012345678908320301223317991231"),
        ] {
            check(
                &words(&format!("0 {header} {GTIN_GROUPS} 01001100001110101001 1001010111111111")),
                false,
                expected,
            );
        }
        check(
            &words(&format!("1 0111000 {GTIN_GROUPS} 00011000001100110011 1001011000000000")),
            true,
            b"01900123456789083100099123",
        );
        check(
            &words(&format!("0 0111111 {GTIN_GROUPS} 00000000000000000000 0000000000000000")),
            false,
            b"0190012345678908320000000017000100",
        );
    }

    #[test]
    fn price_headers() {
        check(
            &words(&format!("0 01100 00 {GTIN_GROUPS} 10 0010001 000")),
            false,
            b"0190012345678908392209",
        );
        check(
            &words(&format!("0 01100 00 {GTIN_GROUPS} 10 0001000 1011111 0011111 0001101 000000")),
            false,
            b"01900123456789083922007\x1d2105",
        );
        check(
            &words(&format!("0 01101 00 {GTIN_GROUPS} 10 0000101000 0010101 0101101 0000001000")),
            false,
            b"019001234567890839320401234",
        );
    }

    #[test]
    fn longest_primary_and_group_size_flag() {
        let source = format!(
            "0 01100 01 {GTIN_GROUPS} 10 {} 1011111 1101100 {} 001000",
            "0001000 ".repeat(7),
            "0001000 ".repeat(19),
        );
        let mut encoded = words(&source);
        assert_eq!(encoded.len(), 21);
        check(
            &encoded,
            false,
            b"01900123456789083922000000000000007\x1d91000000000000000000000000000000000000001",
        );
        encoded[0] ^= 1 << 4;
        assert!(expanded(&encoded).is_none());
    }

    #[test]
    fn general_modes_and_terminators() {
        use GeneralMode::*;

        let out = gp(
            "0000 100000 111110 00100 1000000 1011001 1011010 1110011
             11111011 11111100 00100 00101 01111 0010011 1001001 0000001",
            Numeric,
        ).unwrap();
        assert_eq!(out.as_slice(), b"A/AZaz_ 0\x1d105");
        for (mode, sequence, expected) in [
            (Numeric, "1111010 0001000", &b"\x1d400"[..]),
            (Numeric, "1011111 0010101", &b"7\x1d12"[..]),
            (Numeric, "1011111", &b"7"[..]),
            (Numeric, "1011111 00000010000", &b"7"[..]),
            (Numeric, "000", &b""[..]),
            (Numeric, "0010", &b"1"[..]),
            (Numeric, "01010", &b"4"[..]),
            (Numeric, "101000", &b"9"[..]),
            (Alphanumeric, "100000 000 0001000", &b"A00"[..]),
            (Alphanumeric, "100000 01111", &b"A\x1d"[..]),
            (Alphanumeric, "0010000100001", &b""[..]),
            (Iso646, "1011010 000 0001000", &b"a00"[..]),
            (Iso646, "1011010 01111", &b"a\x1d"[..]),
        ] {
            assert_eq!(gp(sequence, mode).unwrap().as_slice(), expected, "{sequence}");
        }
    }

    #[test]
    fn malformed_payloads_and_general_codes() {
        use GeneralMode::*;

        for words in [&[0; 2][..], &[0; 22], &[19, 673, 4096], &[275, 673, 16], &[531, 673, 16]] {
            assert!(expanded(words).is_none(), "{words:?}");
        }
        for literal in [
            // Out-of-range GTIN indicator and group, fixed header with missing
            // data or an extra word, invalid compressed date and weight.
            format!("0 1 00 1010 {GTIN_GROUPS}"),
            "0 1 00 0000 1111101000 0011101010 1000110111 1101111010".into(),
            format!("0 0100 {GTIN_GROUPS} 000"),
            format!("0 0100 {GTIN_GROUPS} 000000000000000 000000000000"),
            format!("0 0111000 {GTIN_GROUPS} 01001100001110101001 1001011000000001"),
            format!("0 0111000 {GTIN_GROUPS} 11110100001001000000 1001011000000000"),
            // Reserved currency, truncated date, missing amount, and no AI.
            format!("0 01101 10 {GTIN_GROUPS} 10 1111101000 0010101 00000"),
            format!("0 0111001 {GTIN_GROUPS} 01001100001110101001 0000"),
            format!("0 01100 00 {GTIN_GROUPS} 10 0000001000"),
            "0 00 00 0000 100000 00100 00100 00100 00100 0".into(),
            "0 00 00 0000 00100 00100 00100 00100 00100 00".into(),
            "0 00 00 0010011 0110011 1111000 0010011 000".into(),
        ] {
            let input = words(&literal);
            assert!(expanded(&input).is_none(), "{literal}");
        }
        for (mode, literal) in [
            (Numeric, "01"),
            (Numeric, "00001"),
            (Numeric, "101100"),
            (Numeric, "010110"),
            (Numeric, "0000000"),
            (Alphanumeric, "111111"),
            (Alphanumeric, "10000"),
            (Alphanumeric, "0000000"),
            (Iso646, "101101"),
            (Iso646, "1110100"),
            (Iso646, "11111101"),
        ] {
            assert!(gp(literal, mode).is_none(), "{literal}");
        }
    }

    #[test]
    fn bit_view_and_output_bounds() {
        let bytes = [0xad, 0x0b, 0xaa, 0x47, 0xff];
        assert!(Bits::from_bytes(&bytes, 41).is_none());
        let mut bits = Bits::from_bytes(&bytes, 37).unwrap();
        assert_eq!(bits.read(33), None);
        assert_eq!(bits.peek(32), Some(0xad0baa47));
        assert_eq!(bits.read(3), Some(5));
        assert_eq!(bits.read(32), Some(0x685d523f));
        assert_eq!(bits.read(3), None);
        assert_eq!(bits.read(2), Some(3));
        assert_eq!(bits.read(1), None);

        let mut out = Output::<4>::new();
        assert_eq!(out.decimal(3, 7), Some(()));
        assert_eq!(out.extend(b"99"), None);
        assert_eq!(out.decimal(1, 10), None);
        assert_eq!(out.push(b'!'), Some(()));
        assert_eq!(out.push(b'?'), None);
        assert_eq!(out.bytes(), b"007!");
    }
}
