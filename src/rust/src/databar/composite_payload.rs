// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

//! CC-A/CC-B element data (ISO/IEC 24723:2010 §§5.2–5.4).
//! The public ISO preview defines the headers and Table 3; Zint 2.15.0
//! and BWIPP corroborate the Alpha codes and padding. The pinned GS1
//! Barcode Engine witnesses the symbol separator for the separate `]e1`
//! transmissions of GS1 General Specifications §5.11.4.3.

use super::payload::{Bits, General, GeneralMode, Output, SYMBOL_SEPARATOR, date};
use crate::pdf417::decoder::compact_basic_channel;
use super::metadata::MAX_PACKET_BYTES;

const GS: u8 = 0x1d;
// The largest four-column CC-B holds 1,184 bits (Zint 2.15.0
// cc_b_calc_padding). Numeric pairs give the highest field density; eight
// extra bytes more than cover the net expansion of any compressed header.
const MAX_BITS: usize = 1_184;
// The leading method-0 header and separator take ≥11 bits. A non-final
// ]e1 takes ≥22 bits (e.g. numeric AI pair, latch, one digit and separator);
// the last takes ≥11 bits (AI pair and short digit). Each ]e1 starts in
// Numeric and has at least one element; only the initial segment may be empty.
pub(crate) const MAX_EXTRA_PACKETS: usize = 1 + (MAX_BITS - 11 - 11) / 22;
type Data = Output<MAX_PACKET_BYTES>;
type Implied = (&'static [u8], usize);
const LOT: Implied = (b"10", 20);
const SERIAL: Implied = (b"21", 20);
const ASSET: Implied = (b"8004", 30);

enum Field {
    Ordinary,
    Ai,
    Implied(Implied),
}
const AI90_LETTERS: &[u8; 16] = b"BDHIJKLNPQRSTVWZ";

pub(super) struct Secondary {
    data: Data,
    starts: [u16; MAX_EXTRA_PACKETS],
    packet_count: u8,
    escape_start: Option<u16>,
}

impl Secondary {
    fn new() -> Self {
        Self { data: Data::new(), starts: [0; MAX_EXTRA_PACKETS], packet_count: 0, escape_start: None }
    }

    fn split(&mut self) -> Option<()> {
        *self.starts.get_mut(usize::from(self.packet_count))? = self.data.bytes().len() as u16;
        self.packet_count += 1;
        Some(())
    }

    pub(super) fn append_escape(&mut self, words: &[u16], deadline: f64) -> Option<()> {
        let start = self.data.bytes().len();
        self.data.append_with(|out| compact_basic_channel(words, out, deadline).ok())?;
        self.escape_start = Some(start as u16);
        Some(())
    }

    pub(super) fn bytes(&self) -> &[u8] {
        let bytes = self.data.bytes();
        let end = if self.packet_count == 0 {
            self.escape_start.map_or(bytes.len(), usize::from)
        } else {
            usize::from(self.starts[0])
        };
        &bytes[..end]
    }

    pub(super) fn extra_packets(&self) -> impl Iterator<Item = (&'static str, &[u8])> {
        let boundaries = &self.starts[..usize::from(self.packet_count)];
        let bytes = self.data.bytes();
        let escape_start = self.escape_start.map_or(bytes.len(), usize::from);
        boundaries.iter().enumerate().map(move |(i, &start)| {
            let end = boundaries.get(i + 1).map_or(escape_start, |&end| usize::from(end));
            ("]e1", &bytes[usize::from(start)..end])
        }).chain(self.escape_start.map(|_| ("]e2", &bytes[escape_start..])))
    }
}

/// Accepts the exact data-bit span from an independently verified component,
/// including padding but not bits outside its layout's declared capacity.
pub(super) fn decode_bits(bytes: &[u8], bit_len: usize) -> Option<Secondary> {
    if bit_len > MAX_BITS {
        return None;
    }
    let mut bits = Bits::from_bytes(bytes, bit_len)?;
    let mut data = Secondary::new();
    if bits.read(1)? == 0 {
        let mut general = General::new_composite(GeneralMode::Numeric);
        let first = general.next(&mut bits)??;
        fields(&mut data, &mut bits, &mut general, first, Field::Ordinary)?;
    } else if bits.read(1)? == 0 {
        date_lot(&mut data, &mut bits)?;
    } else {
        ai90(&mut data, &mut bits)?;
    }
    (bits.remaining() == 0).then_some(data)
}

pub(super) fn decode_component(bytes: &[u8], bit_len: usize, escape: Option<&[u16]>, deadline: f64)
    -> Option<Secondary>
{
    let mut payload = if bit_len == 0 && escape.is_some() {
        Secondary::new()
    } else {
        decode_bits(bytes, bit_len)?
    };
    if let Some(words) = escape {
        payload.append_escape(words, deadline)?;
    }
    Some(payload)
}

fn date_lot(data: &mut Secondary, bits: &mut Bits<'_>) -> Option<()> {
    let mut general = General::new_composite(GeneralMode::Numeric);
    let has_date = bits.peek(2)? != 3;
    if has_date {
        let value = bits.read(16)?;
        data.data.extend(if bits.read(1)? == 0 { b"11" } else { b"17" })?;
        date(&mut data.data, value)?;
    } else {
        bits.read(2)?; // No date: the lot is mandatory.
    }
    let first = general.next(bits)??;
    if has_date && first == GS {
        // The required no-lot indicator is not transmitted, even when
        // its Numeric pair also contains the first digit of another AI.
        match general.next(bits)? {
            Some(byte) => fields(data, bits, &mut general, byte, Field::Ai),
            None => Some(()),
        }
    } else {
        fields(data, bits, &mut general, first, Field::Implied(LOT))
    }
}

fn ai90(data: &mut Secondary, bits: &mut Bits<'_>) -> Option<()> {
    use GeneralMode::{Alphanumeric, Numeric};
    let mode = if bits.read(1)? == 0 {
        Some(Alphanumeric)
    } else if bits.read(1)? == 0 {
        Some(Numeric)
    } else {
        None // AI 90's dedicated Alpha scheme.
    };
    let cropped = if bits.read(1)? == 0 {
        None
    } else if bits.read(1)? == 0 {
        Some(SERIAL)
    } else {
        Some(ASSET)
    };
    let number = bits.read(5)?;
    let (number, letter) = if number == 31 {
        let number = bits.read(10)?;
        let letter = b'A' + bits.read(5)? as u8;
        if number > 999 || letter > b'Z' || (number < 31 && AI90_LETTERS.contains(&letter)) {
            return None;
        }
        (number, letter)
    } else {
        (number, AI90_LETTERS[bits.read(4)? as usize])
    };

    data.data.extend(b"90")?;
    let value_start = data.data.bytes().len();
    if number != 0 {
        data.data.decimal(number.ilog10() as usize + 1, number)?;
    }
    data.data.push(letter)?;
    let mut general = General::new_composite(mode.unwrap_or(Numeric));
    let stop = loop {
        let token = if mode.is_some() { general.next(bits)? } else { alpha(bits)? };
        match token {
            None | Some(GS | SYMBOL_SEPARATOR) => break token,
            Some(byte) => data.data.push(byte)?,
        }
    };
    if data.data.bytes().len() - value_start > 30 {
        return None;
    }
    let next = if stop == Some(GS) {
        let next = general.next(bits)?;
        if next.is_some_and(|byte| byte != SYMBOL_SEPARATOR) {
            data.data.push(GS)?;
        }
        next
    } else {
        stop
    };
    match next {
        Some(byte) => fields(data, bits, &mut general, byte, cropped.map_or(Field::Ai, Field::Implied)),
        None if cropped.is_some() => None,
        None => Some(()),
    }
}

fn alpha(bits: &mut Bits<'_>) -> Option<Option<u8>> {
    let width = bits.remaining().min(5);
    let code = bits.read(width)?;
    if width < 5 {
        // No room for the full Alpha FNC1 that introduces numeric padding.
        // A right-truncated prefix of that marker, or exact end, is legal.
        return (code == (1 << width) - 1).then_some(None);
    }
    Some(Some(match code {
        0..=25 => b'A' + code as u8,
        26..=30 => b'0' + (code as u8 - 26) * 2 + bits.read(1)? as u8,
        31 => GS,
        _ => unreachable!(),
    }))
}

/// Read GS-separated elements and separate symbol packets without copying
/// their bytes. Only the compressed header's own AIs are interpreted.
fn fields(
    data: &mut Secondary,
    bits: &mut Bits<'_>,
    general: &mut General,
    mut first: u8,
    mut field: Field,
) -> Option<()> {
    if first == SYMBOL_SEPARATOR {
        if matches!(field, Field::Implied(_)) {
            return None;
        }
        data.split()?;
        field = Field::Ai;
        first = general.next(bits)??;
    }
    loop {
        if matches!(first, GS | SYMBOL_SEPARATOR) {
            return None;
        }
        let current = core::mem::replace(&mut field, Field::Ai);
        if let Field::Implied((prefix, _)) = current {
            data.data.extend(prefix)?;
        }
        let start = data.data.bytes().len();
        data.data.push(first)?;
        let stop = loop {
            match general.next(bits)? {
                stop @ (Some(GS | SYMBOL_SEPARATOR) | None) => break stop,
                Some(byte) => data.data.push(byte)?,
            }
        };
        let part = &data.data.bytes()[start..];
        match current {
            Field::Implied((_, max)) if part.len() > max => return None,
            Field::Ai if part.len() < 3 || !part[..2].iter().all(u8::is_ascii_digit) => return None,
            // Method 0's first ordinary field may omit the AI for interoperability.
            _ => {}
        }
        // Do not transmit a GS at the end of an independent packet.
        let next = if stop == Some(GS) { general.next(bits)? } else { stop };
        match next {
            None => return Some(()),
            Some(SYMBOL_SEPARATOR) => {
                data.split()?;
                first = general.next(bits)??;
            }
            Some(byte) => {
                data.data.push(GS)?;
                first = byte;
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    // Literal code groups transcribed from the date and AI 90 equations in
    // ISO/IEC 24723 §§5.3.1–2 and the general/Alpha writer code tables. Only
    // packing is shared across these controls, not compaction or padding.
    fn literal(groups: &str) -> Option<Secondary> {
        let mut bytes = [0u8; MAX_BITS / 8];
        let mut len = 0;
        for code in groups.bytes().filter(|byte| !byte.is_ascii_whitespace()) {
            assert!(matches!(code, b'0' | b'1'));
            bytes[len / 8] |= (code - b'0') << (7 - len % 8);
            len += 1;
        }
        decode_bits(&bytes[..len.div_ceil(8)], len)
    }

    #[test]
    fn general_purpose_ends_and_separators() {
        for (bits, expected) in [
            ("0 0011111 0000 00100 1011010 01111 0010011 001000", &b"21a\x1d101"[..]),
            ("0 0011111 0000 100000 01111 0000 00100 00", &b"21A"[..]),
            ("0 0011111 0011101 0000 00100 00", &b"211"[..]),
            ("0 0011111 0110", &b"215"[..]),
            ("0 0011111 01100", &b"215"[..]),
            ("0 0011111 011000", &b"215"[..]),
        ] {
            assert_eq!(literal(bits).unwrap().bytes(), expected, "{bits}");
        }
    }

    #[test]
    fn method_zero_accepts_first_field_without_an_ai() {
        for (bits, expected) in [
            // 78 data bits after independently sampling the reported four-column CC-A.
            ("0 0000 00111 100011 111100 00100 1011101 1011010 1101101 1011010 \
               00100 00100 00100 00100 001", &b"2D-data"[..]),
            ("0 0000 100000", &b"A"[..]),
            ("0 0011111", &b"21"[..]),
            ("0 0000 100000 01111 0011111 0010", &b"A\x1d211"[..]),
        ] {
            let got = literal(bits).unwrap();
            assert_eq!(got.bytes(), expected, "{bits}");
            assert!(got.extra_packets().next().is_none());
        }
    }

    #[test]
    fn compressed_date_and_lot() {
        for (bits, expected) in [
            // ISO Figure 1: expiration (17)010615 followed by (10)A123456.
            (
                "10 0000001000101111 1 0000 100000 000 0010101 0101101 1000101 \
                 0000 00100 00100 00100 00100 0",
                &b"1701061510A123456"[..],
            ),
            (
                "10 1001010010000010 0 0000 01111 0000 00100 00100 00100",
                &b"11990102"[..],
            ),
            // No-lot FNC1 occupies the first half of the pair FNC1+2.
            ("10 0000000000100000 1 1111000 0010110 00", &b"17000200213"[..]),
            ("10 11 0000 100001 01111 0011111 0100", &b"10B\x1d213"[..]),
            ("10 1001010111111111 1 0000 01111", &b"17991231"[..]),
        ] {
            assert_eq!(literal(bits).unwrap().bytes(), expected, "{bits}");
        }
    }

    #[test]
    fn compressed_ai90_all_modes_and_cropped_prefixes() {
        for (bits, expected) in [
            ("11 0 0 00000 0000 100000 00100 1011010 01111 0011111 0011101", &b"90BAa\x1d211"[..]),
            ("11 10 11 11111 0000011111 00000 1111111 1100111", &b"9031A\x1d8004987"[..]),
            ("11 11 10 00101 1111 00000 111011 11111 0010101 0011", &b"905ZA7\x1d21122"[..]),
            ("11 11 0 00000 0000 11001", &b"90BZ"[..]),
            ("11 11 0 00000 0000 11001 111", &b"90BZ"[..]),
            ("11 11 0 00000 0000 11001 11111 0000 00100 00", &b"90BZ"[..]),
            ("11 10 0 11111 0000000000 00000 0000 00100", &b"90A"[..]),
            ("11 10 10 00000 0000 0111110 0001001", &b"90B4\x1d2101"[..]),
            ("11 10 0 11110 1111", &b"9030Z"[..]),
            ("11 10 0 11111 1111100111 11001", &b"90999Z"[..]),
        ] {
            assert_eq!(literal(bits).unwrap().bytes(), expected, "{bits}");
        }
    }

    #[test]
    fn maximum_cc_b_span_is_not_limited_to_256_bytes() {
        let mut bits = String::from("0 ");
        let mut expected = Vec::new();
        for (i, prefix) in ["1101100", "1101101", "1101110", "1101111"].into_iter().enumerate() {
            if i != 0 {
                expected.push(GS);
            }
            expected.extend_from_slice(&[b'9', b'1' + i as u8]);
            expected.extend_from_slice(&[b'0'; 79]);
            bits.push_str(prefix);
            bits.push_str(&"0001000".repeat(39)); // 00 pairs
            bits.push_str("0010010"); // 0+FNC1, terminal in the last element
        }
        bits.push_str("0000");
        bits.push_str(&"00100".repeat(6));
        bits.push('0');
        assert_eq!(bits.trim().len() - 1, MAX_BITS);
        assert_eq!(expected.len(), 327);
        assert_eq!(literal(&bits).unwrap().bytes(), expected.as_slice());
    }

    #[test]
    fn separator_transmissions_reset_to_numeric_and_keep_gs_only_inside_packets() {
        // ]e0=21A, ]e1=10a<GS>21B, ]e1=219. The first separator is
        // Alphanumeric 63, the second ISO646 253. The FNC1 immediately
        // before the first separator is not part of the transmission.
        let value = literal(
            "0 0011111 0000 100000 01111 0000 111111
             0010011 0000 00100 1011010 01111 0011111 0000 100001 00100 11111101
             0011111 1010",
        ).unwrap();
        assert_eq!(value.bytes(), b"21A");
        assert!(value.extra_packets().eq([
            ("]e1", &b"10a\x1d21B"[..]),
            ("]e1", &b"219"[..]),
        ]));

        let empty = literal("0 0000 111111 0011111 0010").unwrap();
        assert_eq!(empty.bytes(), b"");
        assert!(empty.extra_packets().eq([("]e1", &b"211"[..])]));
    }

    #[test]
    fn separator_after_compressed_fields() {
        for (bits, expected) in [
            ("10 11 0000 100001 111111 0011111 0010", &b"10B"[..]),
            // Required no-lot FNC1, then packet boundary.
            ("10 1001010111111111 1 0000 01111 0000 111111 0011111 0010", &b"17991231"[..]),
            ("11 0 0 00000 0000 100000 111111 0011111 0010", &b"90BA"[..]),
            // Alpha must first exit via Alpha FNC1; there is no Alpha separator code.
            ("11 11 0 00000 0000 11001 11111 0000 111111 0011111 0010", &b"90BZ"[..]),
        ] {
            let value = literal(bits).unwrap();
            assert_eq!(value.bytes(), expected, "{bits}");
            assert!(value.extra_packets().eq([("]e1", &b"211"[..])]), "{bits}");
        }
    }

    #[test]
    fn maximum_number_of_nonempty_packets() {
        // Method 0 with an empty initial segment. Every complete 22-bit
        // group is AI 91, alphanumeric latch, digit 1, symbol separator.
        let mut bits = String::from("0 0000 111111 ");
        bits.push_str(&"1101100 0000 00110 111111 ".repeat(52));
        bits.push_str("1101100 0011101 0000 00100 00100 0");
        assert_eq!(bits.bytes().filter(|byte| !byte.is_ascii_whitespace()).count(), MAX_BITS);
        let value = literal(&bits).unwrap();
        assert!(value.bytes().is_empty());
        assert!(value.extra_packets().eq([("]e1", &b"911"[..]); 53]));
    }

    #[test]
    fn basic_channel_preserves_packet_order_and_literal_bytes() {
        let bytes = [0x07, 0xe7, 0xca, 0x81];
        let decode = |words| decode_component(&bytes, 32, Some(words), f64::INFINITY);
        let got = decode(&[900, 1, 913, 255, 901, 0, 92, 900, 32, 902, 1, 223]).unwrap();
        assert_eq!(got.bytes(), b"");
        assert!(got.extra_packets().eq([("]e1", &b"2112"[..]), ("]e2", &b"AB\xff\0\\BC123"[..])]));
        for words in [&[900, 913][..], &[901], &[901, 256], &[926, 1, 2, 900, 1], &[927, 3, 900, 1]] {
            assert!(decode(words).is_none(), "{words:?}");
        }
        let empty_prefix = decode_component(&[], 0, Some(&[901, 29]), f64::INFINITY).unwrap();
        assert!(empty_prefix.extra_packets().eq([("]e2", &b"\x1d"[..])]));
        assert!(decode_component(&bytes, 32, Some(&[901, 29]), 0.).is_none());
    }

    #[test]
    fn malformed_compressed_fields_never_publish_partial_data() {
        for bits in [
            "",
            "1",
            "0 0011111 0110 01", // nonzero short-terminal filler
            "0 0011111 1011", // reserved short-terminal value
            "0 0011111 0000 10000", // truncated alphanumeric letter
            "0 0011111 0000 100000 01111 1111000 0010110", // empty element between two FNC1s
            "0 0000 100000 01111 0000 100001", // no AI in the second field
            "0 0000 100000 111111 0000 100001", // no AI in the separate transmission
            "0 0000 100000 01111 0011111", // AI but no value in the second field
            "10 1001011000000000 1 0000 01111", // date value 38,400
            "10 0000000000000000 0 0000 00100", // missing no-lot FNC1
            "10 11 0000 01111", // absent date requires a nonempty lot
            "11 10 0 11111 1111101000 00000", // AI 90 compressed number 1,000
            "11 10 0 11111 0000000000 11010", // invalid extended letter
            "11 10 0 11111 0000000000 00001", // B must use the short prefix here
            "11 11 10 00000 0000 00000 11111 0000 00100", // crop without an element
            "11 11 0 00000 0000 11101", // truncated Alpha digit
            "11 11 0 00000 0000 101", // noncanonical short Alpha tail
            "0 0000 111111", // trailing separator without a new element
            "0 0000 111111 0000 111111 0011111 0010", // empty additional packet
            "0 0000 111111 0011111", // AI but no additional value
            "10 11 0000 111111 0011111 0010", // required lot missing
            "11 0 10 00000 0000 111111 0011111 0010", // cropped AI cannot cross packets
        ] {
            assert!(literal(bits).is_none(), "{bits}");
        }
        assert!(decode_bits(&[0], 9).is_none());
        assert!(decode_bits(&[0; MAX_BITS / 8 + 1], MAX_BITS + 1).is_none());
    }
}
