// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

//! ISO/IEC 16023 message controls and optional, segment-aware text projection.

use crate::clock::perf_counter;

use super::{MAX_BYTES, MAX_ECI};

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub(crate) struct Eci {
    pub(crate) offset: u32,
    pub(crate) assignment: u32,
}

impl Eci {
    const EMPTY: Self = Self { offset: 0, assignment: 0 };
}

#[derive(Debug)]
pub(crate) struct Payload {
    bytes: [u8; MAX_BYTES],
    byte_len: usize,
    eci: [Eci; MAX_ECI],
    eci_len: usize,
    pub(crate) sequence_index: i32,
    pub(crate) sequence_count: u32,
}

impl Payload {
    pub(crate) const fn new() -> Self {
        Self {
            bytes: [0; MAX_BYTES], byte_len: 0, eci: [Eci::EMPTY; MAX_ECI], eci_len: 0,
            sequence_index: -1, sequence_count: 0,
        }
    }

    pub(crate) fn clear(&mut self) {
        self.bytes[..self.byte_len].fill(0);
        self.eci[..self.eci_len].fill(Eci::EMPTY);
        self.byte_len = 0;
        self.eci_len = 0;
        self.sequence_index = -1;
        self.sequence_count = 0;
    }

    pub(crate) fn copy_from(&mut self, source: &Self) {
        if source.byte_len < self.byte_len {
            self.bytes[source.byte_len..self.byte_len].fill(0);
        }
        if source.eci_len < self.eci_len {
            self.eci[source.eci_len..self.eci_len].fill(Eci::EMPTY);
        }
        self.byte_len = source.byte_len;
        self.eci_len = source.eci_len;
        self.bytes[..self.byte_len].copy_from_slice(source.bytes());
        self.eci[..self.eci_len].copy_from_slice(source.eci());
        self.sequence_index = source.sequence_index;
        self.sequence_count = source.sequence_count;
    }

    pub(crate) fn bytes(&self) -> &[u8] {
        &self.bytes[..self.byte_len]
    }

    pub(crate) fn eci(&self) -> &[Eci] {
        &self.eci[..self.eci_len]
    }

    /// Parse contiguous corrected message words, without mode, carrier or parity words.
    pub(crate) fn parse(&mut self, message: &[u16], deadline: f64) -> Option<()> {
        self.clear();
        let result = self.parse_message(message, deadline);
        if result.is_none() {
            self.clear();
        }
        result
    }

    fn parse_message(&mut self, mut input: &[u16], deadline: f64) -> Option<()> {
        // ISO/IEC 16023 §4.9: only the initial Set A pad introduces append.
        if let [33, rest @ ..] = input {
            input = rest;
            let word = next_word(&mut input)?;
            let index = word >> 3;
            let count = (word & 7) + 1;
            if count < 2 || index >= count {
                return None;
            }
            self.sequence_index = i32::from(index);
            self.sequence_count = u32::from(count);
        }

        let mut latched = Set::A;
        let mut shift: Option<(Set, u8)> = None;
        let mut tokens = 0;
        while !input.is_empty() {
            if tokens % 16 == 0 {
                (perf_counter() < deadline).then_some(())?;
            }
            tokens += 1;
            let word = next_word(&mut input)?;
            let active = shift.map_or(latched, |(set, _)| set);
            match active.token(word) {
                Token::Byte(byte) => {
                    *self.bytes.get_mut(self.byte_len)? = byte;
                    self.byte_len += 1;
                }
                Token::Eci => {
                    let assignment = eci_assignment(&mut input)?;
                    *self.eci.get_mut(self.eci_len)? = Eci { offset: self.byte_len as u32, assignment };
                    self.eci_len += 1;
                }
                Token::Numeric => self.numeric(&mut input)?,
                Token::Pad if shift.is_none() => {
                    // Padding is a suffix, not a terminator hiding arbitrary words.
                    return (input.iter().all(|&word| latched.is_pad(word)) && perf_counter() < deadline)
                        .then_some(());
                }
                Token::Latch(set) if shift.is_none() => latched = set,
                Token::Shift(set, count) if shift.is_none() => {
                    shift = Some((set, count));
                    continue;
                }
                Token::Lock if shift == Some((active, 1)) => latched = active,
                _ => return None,
            }
            // A multicodeword ECI or numeric compaction is one interpreted token.
            if let Some((set, left)) = shift {
                shift = (left > 1).then_some((set, left - 1));
            }
        }
        (shift.is_none() && perf_counter() < deadline).then_some(())
    }

    fn numeric(&mut self, input: &mut &[u16]) -> Option<()> {
        let mut value = 0;
        for _ in 0..5 {
            value = (value << 6) | u32::from(next_word(input)?);
        }
        if value >= 1_000_000_000 {
            return None;
        }
        let end = self.byte_len + 9;
        for digit in self.bytes.get_mut(self.byte_len..end)?.iter_mut().rev() {
            *digit = b'0' + (value % 10) as u8;
            value /= 10;
        }
        self.byte_len = end;
        Some(())
    }

    /// Write UTF-8 into caller-owned storage reserved for up to `2 * MAX_BYTES` bytes.
    /// `None` means interrupted; `Some(false)` means the bytes have no supported text.
    pub(crate) fn write_text(&self, text: &mut String, deadline: f64) -> Option<bool> {
        text.clear();
        let result = self.append_segments(text, deadline);
        if result != Some(true) {
            text.clear();
        }
        result
    }

    fn append_segments(&self, text: &mut String, deadline: f64) -> Option<bool> {
        let mut start = 0;
        let mut assignment = 3; // ISO/IEC 16023 §4.4.2: Latin-1 by default.
        for (index, next) in self.eci().iter().map(Some).chain(std::iter::once(None)).enumerate() {
            if index % 16 == 0 {
                (perf_counter() < deadline).then_some(())?;
            }
            let end = next.map_or(self.byte_len, |control| control.offset as usize);
            let segment = &self.bytes[start..end];
            match assignment {
                3 => text.extend(segment.iter().copied().map(char::from)),
                26 => match std::str::from_utf8(segment) {
                    Ok(value) => text.push_str(value),
                    Err(_) => return (perf_counter() < deadline).then_some(false),
                },
                _ => return (perf_counter() < deadline).then_some(false),
            }
            start = end;
            if let Some(control) = next {
                assignment = control.assignment;
            }
        }
        (perf_counter() < deadline).then_some(true)
    }
}

fn next_word(input: &mut &[u16]) -> Option<u16> {
    let (&word, tail) = input.split_first()?;
    *input = tail;
    (word < 64).then_some(word)
}

fn eci_assignment(input: &mut &[u16]) -> Option<u32> {
    // ISO/IEC 16023 §4.6.3, Table 3: the first word's leading ones count
    // continuation words. Longer representations of low assignments are legal.
    let first = next_word(input)?;
    let (mask, continuation) = match first {
        0..=31 => (31, 0),
        32..=47 => (15, 1),
        48..=55 => (7, 2),
        56..=59 => (3, 3),
        _ => return None,
    };
    let mut value = u32::from(first & mask);
    for _ in 0..continuation {
        value = (value << 6) | u32::from(next_word(input)?);
    }
    (value <= 999_999).then_some(value)
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Set {
    A,
    B,
    C,
    D,
    E,
}

enum Token {
    Byte(u8),
    Shift(Set, u8),
    Latch(Set),
    Lock,
    Pad,
    Eci,
    Numeric,
}

impl Set {
    fn is_pad(self, word: u16) -> bool {
        matches!((self, word), (Self::A | Self::B, 33) | (Self::B, 55 | 58) | (Self::E, 28 | 29))
    }

    fn token(self, word: u16) -> Token {
        use Set::*;
        match (self, word) {
            (_, 27) => Token::Eci,
            (_, 31) => Token::Numeric,
            (B, 56) => Token::Shift(A, 2),
            (B, 57) => Token::Shift(A, 3),
            (A, 59) => Token::Shift(B, 1),
            (B, 59) => Token::Shift(A, 1),
            (C, 60) | (D, 61) | (E, 62) => Token::Lock,
            (_, 60) => Token::Shift(C, 1),
            (_, 61) => Token::Shift(D, 1),
            (_, 62) => Token::Shift(E, 1),
            (B, 63) | (C | D | E, 58) => Token::Latch(A),
            (_, 63) => Token::Latch(B),
            _ if self.is_pad(word) => Token::Pad,
            _ => Token::Byte(BYTES[self as usize][word as usize]),
        }
    }
}

// ISO/IEC 16023 Annex A: data octets indexed by code set and six-bit word.
// Invert the byte assignments in pinned Zint backend/maxicode.h (NOTICE-MaxiCode).
// Zeroes at Table 1 control positions are not data; token() handles them first.
#[rustfmt::skip]
const BYTES: [[u8; 64]; 5] = [
    [ // A
        b'\r', b'A', b'B', b'C', b'D', b'E', b'F', b'G',
        b'H', b'I', b'J', b'K', b'L', b'M', b'N', b'O',
        b'P', b'Q', b'R', b'S', b'T', b'U', b'V', b'W',
        b'X', b'Y', b'Z', 0, 0x1c, 0x1d, 0x1e, 0,
        b' ', 0, b'"', b'#', b'$', b'%', b'&', b'\'',
        b'(', b')', b'*', b'+', b',', b'-', b'.', b'/',
        b'0', b'1', b'2', b'3', b'4', b'5', b'6', b'7',
        b'8', b'9', b':', 0, 0, 0, 0, 0,
    ],
    [ // B
        b'`', b'a', b'b', b'c', b'd', b'e', b'f', b'g',
        b'h', b'i', b'j', b'k', b'l', b'm', b'n', b'o',
        b'p', b'q', b'r', b's', b't', b'u', b'v', b'w',
        b'x', b'y', b'z', 0, 0x1c, 0x1d, 0x1e, 0,
        b'{', 0, b'}', b'~', 0x7f, b';', b'<', b'=',
        b'>', b'?', b'[', b'\\', b']', b'^', b'_', b' ',
        b',', b'.', b'/', b':', b'@', b'!', b'|', 0,
        0, 0, 0, 0, 0, 0, 0, 0,
    ],
    [ // C
        0xc0, 0xc1, 0xc2, 0xc3, 0xc4, 0xc5, 0xc6, 0xc7,
        0xc8, 0xc9, 0xca, 0xcb, 0xcc, 0xcd, 0xce, 0xcf,
        0xd0, 0xd1, 0xd2, 0xd3, 0xd4, 0xd5, 0xd6, 0xd7,
        0xd8, 0xd9, 0xda, 0, 0x1c, 0x1d, 0x1e, 0,
        0xdb, 0xdc, 0xdd, 0xde, 0xdf, 0xaa, 0xac, 0xb1,
        0xb2, 0xb3, 0xb5, 0xb9, 0xba, 0xbc, 0xbd, 0xbe,
        0x80, 0x81, 0x82, 0x83, 0x84, 0x85, 0x86, 0x87,
        0x88, 0x89, 0, b' ', 0, 0, 0, 0,
    ],
    [ // D
        0xe0, 0xe1, 0xe2, 0xe3, 0xe4, 0xe5, 0xe6, 0xe7,
        0xe8, 0xe9, 0xea, 0xeb, 0xec, 0xed, 0xee, 0xef,
        0xf0, 0xf1, 0xf2, 0xf3, 0xf4, 0xf5, 0xf6, 0xf7,
        0xf8, 0xf9, 0xfa, 0, 0x1c, 0x1d, 0x1e, 0,
        0xfb, 0xfc, 0xfd, 0xfe, 0xff, 0xa1, 0xa8, 0xab,
        0xaf, 0xb0, 0xb4, 0xb7, 0xb8, 0xbb, 0xbf, 0x8a,
        0x8b, 0x8c, 0x8d, 0x8e, 0x8f, 0x90, 0x91, 0x92,
        0x93, 0x94, 0, b' ', 0, 0, 0, 0,
    ],
    [ // E
        0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07,
        0x08, 0x09, 0x0a, 0x0b, 0x0c, 0x0d, 0x0e, 0x0f,
        0x10, 0x11, 0x12, 0x13, 0x14, 0x15, 0x16, 0x17,
        0x18, 0x19, 0x1a, 0, 0, 0, 0x1b, 0,
        0x1c, 0x1d, 0x1e, 0x1f, 0x9f, 0xa0, 0xa2, 0xa3,
        0xa4, 0xa5, 0xa6, 0xa7, 0xa9, 0xad, 0xae, 0xb6,
        0x95, 0x96, 0x97, 0x98, 0x99, 0x9a, 0x9b, 0x9c,
        0x9d, 0x9e, 0, b' ', 0, 0, 0, 0,
    ],
];

#[cfg(test)]
mod tests {
    use super::*;

    const UNLIMITED: f64 = f64::INFINITY;

    #[test]
    fn iso_annex_h_example() {
        // Table H.1 message words, without the mode or ECC intervening at S11-S20.
        let words = [13, 63, 1, 24, 9, 59, 3, 15, 4, 5, 47, 57, 40, 49, 57, 47,
                     3, 8, 1, 18, 19, 59, 41, 33, 33];
        let mut payload = Payload::new();
        payload.parse(&words, UNLIMITED).unwrap();
        assert_eq!(payload.bytes(), b"MaxiCode (19 chars)");
        assert_eq!((payload.sequence_index, payload.sequence_count), (-1, 0));
        assert!(payload.eci().is_empty());
    }

    #[test]
    fn shifts_latches_and_locks_restore_the_right_set() {
        let mut payload = Payload::new();
        payload.parse(&[59, 1, 2, 63, 3, 56, 1, 2, 4, 57, 3, 4, 5, 6, 63, 7,
                        60, 60, 0, 61, 36, 1, 61, 61, 2, 62, 62, 4, 0, 63, 8, 55, 58],
                      UNLIMITED).unwrap();
        assert_eq!(payload.bytes(), b"aBcABdCDEfG\xc0\xff\xc1\xe2\x04\x00h");
        payload.parse(&[62, 62, 4, 33, 29, 28], UNLIMITED).unwrap();
        assert_eq!(payload.bytes(), b"\x04\x1d");
        // Switching from C solely to pad can leave exactly the terminal latch.
        payload.parse(&[60, 60, 1, 58], UNLIMITED).unwrap();
        assert_eq!(payload.bytes(), b"\xc1");
    }

    #[test]
    fn preserves_binary_fixture_bytes_and_projects_latin1() {
        let mut payload = Payload::new();
        let mut text = String::with_capacity(2 * MAX_BYTES);
        payload.parse(&[1, 29, 30, 62, 4, 62, 0, 61, 36, 60, 48, 62, 47, 61, 17, 26, 33],
                      UNLIMITED).unwrap();
        assert_eq!(payload.bytes(), b"A\x1d\x1e\x04\x00\xff\x80\xb6\xf1Z");
        assert_eq!(payload.write_text(&mut text, UNLIMITED), Some(true));
        assert_eq!(text, "A\u{1d}\u{1e}\u{4}\0ÿ\u{80}¶ñZ");
    }

    #[test]
    fn projects_eci_segments_strictly_with_byte_offsets() {
        let mut payload = Payload::new();
        let mut text = String::with_capacity(2 * MAX_BYTES);
        payload.parse(&[27, 3, 61, 36, 27, 26, 60, 3, 62, 44, 27, 3, 62, 0, 61, 9, 33],
                      UNLIMITED).unwrap();
        assert_eq!(payload.bytes(), b"\xff\xc3\xa9\x00\xe9");
        assert_eq!(payload.eci(), &[Eci { offset: 0, assignment: 3 }, Eci { offset: 1, assignment: 26 },
                                   Eci { offset: 3, assignment: 3 }]);
        assert_eq!(payload.write_text(&mut text, UNLIMITED), Some(true));
        assert_eq!(text, "ÿé\0é");

        payload.parse(&[27, 26, 60, 3, 27, 26, 62, 44], UNLIMITED).unwrap();
        assert_eq!(payload.bytes(), b"\xc3\xa9");
        assert_eq!(payload.write_text(&mut text, UNLIMITED), Some(false));
        assert!(text.is_empty());

        payload.parse(&[1, 27, 0, 27, 3, 2], UNLIMITED).unwrap();
        assert_eq!(payload.bytes(), b"AB");
        assert_eq!(payload.eci(), &[Eci { offset: 1, assignment: 0 }, Eci { offset: 1, assignment: 3 }]);
        assert_eq!(payload.write_text(&mut text, UNLIMITED), Some(false));
        payload.parse(&[1, 27, 47, 63], UNLIMITED).unwrap();
        assert_eq!(payload.write_text(&mut text, UNLIMITED), Some(false));
        assert!(text.is_empty());
    }

    #[test]
    fn accepts_all_eci_widths_and_opaque_assignment() {
        let mut payload = Payload::new();
        let mut text = String::with_capacity(2 * MAX_BYTES);
        payload.parse(&[27, 32, 0, 27, 47, 63, 27, 48, 16, 0, 27, 55, 63, 63, 27, 56, 8, 0, 0,
                        27, 59, 52, 8, 63, 27, 59, 27, 46, 33, 61, 36, 62, 0, 33], UNLIMITED).unwrap();
        assert!(payload.eci().iter().all(|eci| eci.offset == 0));
        assert!(payload.eci().iter().map(|eci| eci.assignment).eq([0, 1023, 1024, 32767, 32768, 999999, 900001]));
        assert_eq!(payload.bytes(), b"\xff\0");
        assert_eq!(payload.write_text(&mut text, UNLIMITED), Some(false));
    }

    #[test]
    fn structured_append_copy_and_available_empty_text() {
        let mut source = Payload::new();
        let mut target = Payload::new();
        let mut text = String::with_capacity(2 * MAX_BYTES);
        target.parse(&[33, 1, 27, 3, 1, 27, 3, 2, 33], UNLIMITED).unwrap();
        assert_eq!((target.sequence_index, target.sequence_count), (0, 2));
        source.parse(&[33, 63, 27, 26, 33], UNLIMITED).unwrap();
        target.copy_from(&source);
        assert_eq!((target.sequence_index, target.sequence_count), (7, 8));
        assert_eq!(target.bytes(), b"");
        assert_eq!(target.eci(), &[Eci { offset: 0, assignment: 26 }]);
        assert!(target.bytes.iter().all(|&b| b == 0));
        assert!(target.eci[1..].iter().all(|&eci| eci == Eci::EMPTY));
        text.push_str("stale");
        assert_eq!(target.write_text(&mut text, UNLIMITED), Some(true));
        assert!(text.is_empty());
        target.clear();
        assert!(target.eci.iter().all(|&eci| eci == Eci::EMPTY));
        assert_eq!((target.sequence_index, target.sequence_count), (-1, 0));
    }

    #[test]
    fn numeric_compaction_at_symbol_and_storage_capacity() {
        let mut payload = Payload::new();
        let digits = [31, 0, 0, 0, 0, 7];
        let mut full = [0; 93];
        for chunk in full[..90].chunks_exact_mut(6) {
            chunk.copy_from_slice(&digits);
        }
        full[90..].copy_from_slice(&[49, 50, 51]);
        payload.parse(&full, UNLIMITED).unwrap();
        assert_eq!(payload.bytes().len(), 138);
        assert!(payload.bytes()[..135].chunks_exact(9).all(|group| group == b"000000007"));
        assert_eq!(&payload.bytes()[135..], b"123");

        let mut bounded = [1; 97];
        for chunk in bounded[..96].chunks_exact_mut(6) {
            chunk.copy_from_slice(&digits);
        }
        payload.parse(&bounded[..96], UNLIMITED).unwrap();
        assert_eq!(payload.bytes().len(), MAX_BYTES);
        assert_eq!(payload.parse(&bounded, UNLIMITED), None);
        assert!(payload.bytes().is_empty());

        let mut controls = [27; (MAX_ECI + 1) * 2];
        for pair in controls.chunks_exact_mut(2) {
            pair[1] = 3;
        }
        payload.parse(&controls[..2 * MAX_ECI], UNLIMITED).unwrap();
        assert_eq!(payload.eci().len(), MAX_ECI);
        assert_eq!(payload.parse(&controls, UNLIMITED), None);
        assert!(payload.eci().is_empty());
    }

    #[test]
    fn malformed_control_and_expired_calls_leave_no_partial_result() {
        let mut payload = Payload::new();
        for invalid in [
            &[33][..], &[33, 0], &[33, 17], &[33, 64], // append
            &[1, 59], &[63, 57, 1, 2], &[60, 60, 60], &[63, 59, 33], // transitions
            &[1, 33, 2], &[1, 33, 64], &[1, 256], // suffix and word range
            &[31, 0, 0, 0, 0], &[31, 63, 63, 63, 63, 63], // numeric compaction
            &[1, 27], &[27, 32], &[27, 48, 0], &[27, 56, 0, 0], &[27, 60],
            &[27, 59, 52, 9, 0], &[27, 32, 64], // ECI
        ] {
            payload.parse(&[33, 1, 27, 3, 1], UNLIMITED).unwrap();
            assert_eq!(payload.parse(invalid, UNLIMITED), None, "{invalid:?}");
            assert!(payload.bytes().is_empty() && payload.eci().is_empty());
            assert_eq!((payload.sequence_index, payload.sequence_count), (-1, 0));
        }

        let mut text = String::from("stale");
        assert_eq!(payload.parse(&[1], f64::NEG_INFINITY), None);
        assert_eq!(payload.parse(&[1], f64::NAN), None);
        assert_eq!(payload.write_text(&mut text, f64::NEG_INFINITY), None);
        assert!(text.is_empty());
    }
}
