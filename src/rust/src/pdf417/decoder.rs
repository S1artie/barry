// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//
//! Counted bytes are authoritative. Text is strict, segment-aware optional evidence.
//! Row-major sampled codewords enter fixed decoder-internal storage, undergo GF(929)
//! correction, then layout-specific descriptor validation and stream compaction.
//! Full and Compact share a length descriptor; Micro omits it and initially uses
//! byte compaction. No partial parse is published by decode_loaded on failure.
use super::algebra::{expired, CorrectionError, CorrectionScratch};
use super::{Pdf417Candidate, Pdf417Status};
use crate::Pdf417Variant;

/// ECI control retained in encounter order, without interpreting payload as text.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub(crate) struct EciControl {
    /// Payload byte offset at which this control was encountered (0–4096).
    pub offset: u16,
    /// Original ECI control codeword: 925, 926, or 927.
    pub control: u16,
    /// Decoded assignment number, not a Unicode code point.
    pub assignment: u32,
}

/// Metadata retained by one decoder/output slot. No heap clone per candidate.
/// UTF8 belongs to the decoder once, and to PortableBarcode's existing String on commit.
pub(crate) struct Pdf417Record {
    /// True only after complete accepted compaction; false after reset.
    pub present: bool,
    /// Validated Full, Compact, or Micro variant.
    pub variant: Pdf417Variant,
    /// Number of codeword rows in the accepted symbol.
    pub rows: u16,
    /// Number of data/parity codeword columns, excluding framing.
    pub columns: u16,
    /// Full/Compact level 0–8, or None for Micro.
    pub error_correction_level: Option<u8>,
    /// Parity codeword count selected by the validated layout.
    pub error_correction_codewords: u16,
    /// Number of words changed by successful correction.
    pub corrected_codewords: u16,
    /// Last character-set ECI assignment (927), or None when absent.
    pub eci: Option<u32>,
    /// Counted binary payload storage; no NUL-termination or UTF-8 guarantee.
    pub payload: [u8; 4096],
    /// Initialized payload prefix length in bytes, at most 4096.
    pub payload_len: usize,
    /// Whether the decoder's separate UTF-8 prefix is valid optional text evidence.
    pub has_text: bool,
    /// Bounded ECI history; only the counted prefix is meaningful.
    pub eci_controls: [EciControl; 928],
    /// Number of initialized ECI entries, at most 928.
    pub eci_control_count: usize,
    /// Initial 921 reader-programming marker was present.
    pub reader_initialization: bool,
    /// Whether Macro metadata was fully validated.
    pub macro_present: bool,
    /// Macro segment index 0–99998; meaningful only when macro_present.
    pub macro_segment_index: u32,
    /// Macro terminator 922 marked this as the last segment.
    pub macro_last_segment: bool,
    /// Macro file identifier as three decimal bytes per source codeword.
    pub macro_file_id: [u8; 2784],
    /// Initialized file identifier byte count, at most 2784.
    pub macro_file_id_len: usize,
    /// Raw validated optional-field words, including selectors and delimiters.
    pub macro_optional_fields: [u16; 928],
    /// Initialized optional-field word count, at most 928.
    pub macro_optional_count: usize,
}
impl core::fmt::Debug for Pdf417Record {
    /// Show identifying lengths without dumping potentially binary payload storage.
    fn fmt(&self, f: &mut core::fmt::Formatter<'_>) -> core::fmt::Result {
        f.debug_struct("Pdf417Record")
            .field("present", &self.present)
            .field("variant", &self.variant)
            .field("rows", &self.rows)
            .field("columns", &self.columns)
            .field("payload_len", &self.payload_len)
            .finish()
    }
}
impl Pdf417Record {
    /// Create an absent record with empty counted prefixes and no metadata.
    pub(crate) fn new() -> Self {
        Self {
            present: false,
            variant: Pdf417Variant::Full,
            rows: 0,
            columns: 0,
            error_correction_level: None,
            error_correction_codewords: 0,
            corrected_codewords: 0,
            eci: None,
            payload: [0; 4096],
            payload_len: 0,
            has_text: false,
            eci_controls: [EciControl::default(); 928],
            eci_control_count: 0,
            reader_initialization: false,
            macro_present: false,
            macro_segment_index: 0,
            macro_last_segment: false,
            macro_file_id: [0; 2784],
            macro_file_id_len: 0,
            macro_optional_fields: [0; 928],
            macro_optional_count: 0,
        }
    }
    /// Erase previously live prefixes and reset all metadata without reallocating.
    pub(crate) fn clear(&mut self) {
        self.payload[..self.payload_len].fill(0);
        self.eci_controls[..self.eci_control_count].fill(EciControl::default());
        self.macro_file_id[..self.macro_file_id_len].fill(0);
        self.macro_optional_fields[..self.macro_optional_count].fill(0);
        self.present = false;
        self.variant = Pdf417Variant::Full;
        self.rows = 0;
        self.columns = 0;
        self.error_correction_level = None;
        self.error_correction_codewords = 0;
        self.corrected_codewords = 0;
        self.eci = None;
        self.payload_len = 0;
        self.has_text = false;
        self.eci_control_count = 0;
        self.reader_initialization = false;
        self.macro_present = false;
        self.macro_segment_index = 0;
        self.macro_last_segment = false;
        self.macro_file_id_len = 0;
        self.macro_optional_count = 0;
    }
    /// Copy only live prefixes into this independent owner after clearing old data.
    pub(crate) fn copy_from(&mut self, source: &Self) {
        self.clear();
        self.present = source.present;
        self.variant = source.variant;
        self.rows = source.rows;
        self.columns = source.columns;
        self.error_correction_level = source.error_correction_level;
        self.error_correction_codewords = source.error_correction_codewords;
        self.corrected_codewords = source.corrected_codewords;
        self.eci = source.eci;
        self.payload_len = source.payload_len;
        self.payload[..source.payload_len].copy_from_slice(&source.payload[..source.payload_len]);
        self.has_text = source.has_text;
        self.eci_control_count = source.eci_control_count;
        self.eci_controls[..source.eci_control_count]
            .copy_from_slice(&source.eci_controls[..source.eci_control_count]);
        self.reader_initialization = source.reader_initialization;
        self.macro_present = source.macro_present;
        self.macro_segment_index = source.macro_segment_index;
        self.macro_last_segment = source.macro_last_segment;
        self.macro_file_id_len = source.macro_file_id_len;
        self.macro_file_id[..source.macro_file_id_len]
            .copy_from_slice(&source.macro_file_id[..source.macro_file_id_len]);
        self.macro_optional_count = source.macro_optional_count;
        self.macro_optional_fields[..source.macro_optional_count]
            .copy_from_slice(&source.macro_optional_fields[..source.macro_optional_count]);
    }
}

/// Reusable per-owner scratch for sampled words, correction, compaction and pixels.
/// Mutable access serializes reuse; returned public snapshots must copy live data.
pub(crate) struct Pdf417Decoder {
    /// Row-major received/corrected field elements, capacity 928.
    pub(crate) words: Box<[u16; 928]>,
    /// Zero-based missing-word positions, bounded by the counted prefix.
    pub(crate) erasures: Box<[u16; 928]>,
    /// Live number of received words.
    pub(crate) word_count: usize,
    /// Live number of erasure indices.
    pub(crate) erasure_count: usize,
    /// Metadata and bytes for the most recent accepted candidate.
    pub(crate) result: Pdf417Record,
    /// Optional UTF-8 output storage, sized for two bytes per payload byte.
    pub(crate) text: [u8; 8192],
    /// Live UTF-8 byte count; zero when no text evidence is available.
    pub(crate) text_len: usize,
    /// Reused sampling state with standalone subtype admission and candidate reset.
    pub(crate) pixel: super::frontend::PixelScratch,
    correction: CorrectionScratch,
}
impl core::fmt::Debug for Pdf417Decoder {
    /// Report scratch occupancy without copying or exposing payload buffers.
    fn fmt(&self, f: &mut core::fmt::Formatter<'_>) -> core::fmt::Result {
        f.debug_struct("Pdf417Decoder")
            .field("word_count", &self.word_count)
            .field("erasure_count", &self.erasure_count)
            .field("result", &self.result)
            .finish()
    }
}
impl Pdf417Decoder {
    /// Allocate boxed word/correction/pixel scratch once for repeated candidates.
    pub(crate) fn new() -> Self {
        Self {
            words: Box::new([0; 928]),
            erasures: Box::new([0; 928]),
            word_count: 0,
            erasure_count: 0,
            result: Pdf417Record::new(),
            text: [0; 8192],
            text_len: 0,
            pixel: super::frontend::PixelScratch::new(),
            correction: CorrectionScratch::new(),
        }
    }
    /// Clear published output and candidate state while retaining reusable storage.
    pub(crate) fn clear_result(&mut self) {
        self.pixel.clear_candidate();
        self.result.clear();
        self.text[..self.text_len].fill(0);
        self.text_len = 0;
    }
    /// Test entrypoint copying bounded borrowed streams before normal validation.
    /// Uses the supplied absolute deadline, never a renewed correction budget.
    #[cfg(test)]
    pub(crate) fn decode_words(
        &mut self,
        words: &[u16],
        erasures: &[u16],
        candidate: &Pdf417Candidate,
        deadline: f64,
    ) -> Pdf417Status {
        self.clear_result();
        if expired(deadline) {
            return Pdf417Status::Deadline;
        }
        if words.len() > 928 || erasures.len() > 928 {
            return Pdf417Status::NotFound;
        }
        self.words[..words.len()].copy_from_slice(words);
        self.erasures[..erasures.len()].copy_from_slice(erasures);
        if words.len() < self.word_count {
            self.words[words.len()..self.word_count].fill(0);
        }
        if erasures.len() < self.erasure_count {
            self.erasures[erasures.len()..self.erasure_count].fill(0);
        }
        self.word_count = words.len();
        self.erasure_count = erasures.len();
        self.decode_loaded(candidate, deadline)
    }
    /// Validate a loaded row-major stream and publish only a complete result.
    /// Excluded subtype, layout mismatch, failed correction, or malformed
    /// compaction yields NotFound; expiration yields Deadline.
    /// Either failure leaves no published record.
    pub(crate) fn decode_loaded(
        &mut self,
        candidate: &Pdf417Candidate,
        deadline: f64,
    ) -> Pdf417Status {
        self.clear_result();
        if !self.pixel.allows_variant(candidate.variant) {
            return Pdf417Status::NotFound;
        }
        if expired(deadline) {
            return Pdf417Status::Deadline;
        }
        let Some(data_count) = layout_data_count(candidate) else {
            return Pdf417Status::NotFound;
        };
        let total = candidate.rows as usize * candidate.columns as usize;
        if self.word_count != total || self.erasure_count > 928 {
            return Pdf417Status::NotFound;
        }
        let corrected = match self.correction.correct(
            &mut self.words[..total],
            &self.erasures[..self.erasure_count],
            candidate.error_correction_codewords as usize,
            deadline,
        ) {
            Ok(value) => value,
            Err(CorrectionError::Deadline) => return Pdf417Status::Deadline,
            Err(_) => return Pdf417Status::NotFound,
        };
        let micro = candidate.variant == Pdf417Variant::Micro;
        let start = if micro {
            0
        } else {
            if self.words[0] as usize != data_count {
                return Pdf417Status::NotFound;
            }
            1
        };
        self.result.variant = candidate.variant;
        self.result.rows = candidate.rows;
        self.result.columns = candidate.columns;
        self.result.error_correction_level = candidate.error_correction_level;
        self.result.error_correction_codewords = candidate.error_correction_codewords;
        self.result.corrected_codewords = corrected;
        let status = compact(
            &self.words[start..data_count],
            micro,
            &mut self.result,
            &mut self.text,
            &mut self.text_len,
            deadline,
        );
        if status != Pdf417Status::Accepted {
            self.clear_result();
        }
        status
    }
}

/// Return data-word count after validating layout, parity and variant consistency.
/// Full/Compact require 3–90 rows, 1–30 columns and a level-derived parity count;
/// Micro must match its exact enumerated layout. Total storage never exceeds 928.
pub(crate) fn layout_data_count(candidate: &Pdf417Candidate) -> Option<usize> {
    let rows = candidate.rows as usize;
    let columns = candidate.columns as usize;
    let total = rows.checked_mul(columns)?;
    let parity = candidate.error_correction_codewords as usize;
    if total > 928 || parity == 0 || parity > 512 || total <= parity {
        return None;
    }
    match candidate.variant {
        Pdf417Variant::Micro => {
            let layout = super::tables::MICRO_LAYOUTS.get(candidate.micro_layout? as usize)?;
            if candidate.error_correction_level.is_some()
                || layout.rows != candidate.rows
                || layout.columns != candidate.columns
                || layout.parity != candidate.error_correction_codewords
            {
                return None;
            }
        }
        Pdf417Variant::Full | Pdf417Variant::Compact => {
            if !(3..=90).contains(&rows)
                || !(1..=30).contains(&columns)
                || candidate.micro_layout.is_some()
            {
                return None;
            }
            let level = candidate.error_correction_level?;
            if level > 8 || parity != (1usize << (level + 1)) || total - parity < 2 {
                return None;
            }
        }
    }
    Some(total - parity)
}

/// Current stream compaction mode; 901 permits literal trailing byte words.
#[derive(Clone, Copy)]
enum Mode {
    Text,
    Byte901,
    Byte924,
    Numeric,
}

/// Visit the binary values in one PDF417 byte segment. Mode 901 keeps the
/// last one to five words literal; mode 924 accepts whole radix-900 groups.
#[inline]
fn visit_byte_compaction(
    groups_only: bool, words: &[u16], deadline: f64, mut emit: impl FnMut(&[u8]) -> bool,
) -> Result<(), Pdf417Status> {
    let groups = if groups_only {
        if words.is_empty() || words.len() % 5 != 0 {
            return Err(Pdf417Status::NotFound);
        }
        words.len() / 5
    } else {
        words.len().checked_sub(1).ok_or(Pdf417Status::NotFound)? / 5
    };
    let (packed, literals) = words.split_at(groups * 5);
    for group in packed.chunks_exact(5) {
        if expired(deadline) {
            return Err(Pdf417Status::Deadline);
        }
        let mut value = 0u64;
        for &code in group {
            if code >= 900 {
                return Err(Pdf417Status::NotFound);
            }
            value = value * 900 + u64::from(code);
        }
        let bytes = value.to_be_bytes();
        if value > 0xFFFF_FFFF_FFFF || !emit(&bytes[2..]) {
            return Err(Pdf417Status::NotFound);
        }
    }
    for &code in literals {
        let byte = u8::try_from(code).map_err(|_| Pdf417Status::NotFound)?;
        if !emit(&[byte]) {
            return Err(Pdf417Status::NotFound);
        }
    }
    Ok(())
}

/// Decode one explicitly latched PDF417 byte segment into caller scratch.
/// Callers give meaning to the bytes only after their own framing checks.
pub(crate) fn unpack_byte_codewords(
    latch: u16, words: &[u16], output: &mut [u8], deadline: f64,
) -> Result<usize, Pdf417Status> {
    if expired(deadline) {
        return Err(Pdf417Status::Deadline);
    }
    if !matches!(latch, 901 | 924) {
        return Err(Pdf417Status::NotFound);
    }
    let mut end = 0;
    visit_byte_compaction(latch == 924, words, deadline, |bytes| {
        let next = end + bytes.len();
        let Some(target) = output.get_mut(end..next) else { return false };
        target.copy_from_slice(bytes);
        end = next;
        true
    })?;
    Ok(end)
}

/// Text subalphabet selected by persistent latches or one-symbol shifts.
#[derive(Clone, Copy)]
enum Alphabet {
    Alpha,
    Lower,
    Mixed,
    Punctuation,
}
/// Tracks persistent and transient text state, including invalid Alpha shifts.
struct TextState {
    latch: Alphabet,
    shift: Option<Alphabet>,
    invalid: bool,
}
impl TextState {
    /// Start text compaction in the Alpha alphabet without a pending shift.
    fn new() -> Self {
        Self {
            latch: Alphabet::Alpha,
            shift: None,
            invalid: false,
        }
    }
    /// Consume one base-30 text symbol; controls update state without emitting bytes.
    fn symbol(&mut self, value: u16) -> Option<u8> {
        let shifted = self.shift.take();
        if matches!(shifted, Some(Alphabet::Alpha)) && value > 26 {
            self.invalid = true;
            return None;
        }
        let alphabet = shifted.unwrap_or(self.latch);
        match alphabet {
            Alphabet::Alpha => match value {
                0..=25 => Some(b'A' + value as u8),
                26 => Some(b' '),
                27 => {
                    self.latch = Alphabet::Lower;
                    None
                }
                28 => {
                    self.latch = Alphabet::Mixed;
                    None
                }
                29 => {
                    self.shift = Some(Alphabet::Punctuation);
                    None
                }
                _ => None,
            },
            Alphabet::Lower => match value {
                0..=25 => Some(b'a' + value as u8),
                26 => Some(b' '),
                27 => {
                    self.shift = Some(Alphabet::Alpha);
                    None
                }
                28 => {
                    self.latch = Alphabet::Mixed;
                    None
                }
                29 => {
                    self.shift = Some(Alphabet::Punctuation);
                    None
                }
                _ => None,
            },
            Alphabet::Mixed => match value {
                0..=24 => Some(b"0123456789&\r\t,:#-.$/+%*=^"[value as usize]),
                25 => {
                    self.latch = Alphabet::Punctuation;
                    None
                }
                26 => Some(b' '),
                27 => {
                    self.latch = Alphabet::Lower;
                    None
                }
                28 => {
                    self.latch = Alphabet::Alpha;
                    None
                }
                29 => {
                    self.shift = Some(Alphabet::Punctuation);
                    None
                }
                _ => None,
            },
            Alphabet::Punctuation => match value {
                0..=28 => Some(b";<>@[\\]_`~!\r\t,:\n-.$/\"|*()?{}'"[value as usize]),
                29 => {
                    self.latch = Alphabet::Alpha;
                    None
                }
                _ => None,
            },
        }
    }
}

// At most fifteen base900 words produce at most45 decimal digits, including1 sentinel.
/// Convert up to fifteen base-900 words using bounded decimal digit arithmetic.
/// The leading decimal one is mandatory framing and is removed from returned bytes.
fn numeric(words: &[u16], out: &mut [u8; 45]) -> Option<usize> {
    if words.is_empty() || words.len() > 15 {
        return None;
    }
    out.fill(0);
    let mut length = 1;
    for &word in words {
        if word >= 900 {
            return None;
        }
        let mut carry = word as u32;
        for digit in out[..length].iter_mut().rev() {
            let value = *digit as u32 * 900 + carry;
            *digit = (value % 10) as u8;
            carry = value / 10;
        }
        while carry > 0 {
            if length == 45 {
                return None;
            }
            out.copy_within(0..length, 1);
            out[0] = (carry % 10) as u8;
            length += 1;
            carry /= 10;
        }
    }
    if length < 2 || out[0] != 1 {
        return None;
    }
    for i in 1..length {
        out[i - 1] = out[i] + b'0';
    }
    out[length - 1] = 0;
    Some(length - 1)
}

/// Borrowed output prefixes and ECI segment state; no per-segment allocation.
struct Compactor<'a> {
    record: &'a mut Pdf417Record,
    text: &'a mut [u8; 8192],
    text_len: &'a mut usize,
    segment_start: usize,
    charset: Option<u32>,
    text_valid: bool,
}
impl Compactor<'_> {
    /// Append one authoritative payload byte, refusing fixed-buffer overflow.
    fn byte(&mut self, value: u8) -> bool {
        if self.record.payload_len == 4096 {
            return false;
        }
        self.record.payload[self.record.payload_len] = value;
        self.record.payload_len += 1;
        true
    }
    /// Append a byte slice atomically with respect to capacity validation.
    fn bytes(&mut self, values: &[u8]) -> bool {
        if values.len() > 4096 - self.record.payload_len {
            return false;
        }
        let start = self.record.payload_len;
        self.record.payload[start..start + values.len()].copy_from_slice(values);
        self.record.payload_len += values.len();
        true
    }
    /// Convert the completed ECI segment only when its encoding is supported.
    /// Default is strict ASCII; ECI 3 maps Latin-1 and 26 validates UTF-8.
    /// Unsupported assignments invalidate optional text, never the binary payload.
    fn flush_text(&mut self) {
        let end = self.record.payload_len;
        if self.segment_start == end {
            return;
        }
        let bytes = &self.record.payload[self.segment_start..end];
        if self.text_valid {
            match self.charset {
                None => {
                    if !bytes.is_ascii() || *self.text_len + bytes.len() > 8192 {
                        self.text_valid = false;
                    } else {
                        self.text[*self.text_len..*self.text_len + bytes.len()]
                            .copy_from_slice(bytes);
                        *self.text_len += bytes.len();
                    }
                }
                Some(3) => {
                    for &byte in bytes {
                        if byte < 128 {
                            self.text[*self.text_len] = byte;
                            *self.text_len += 1;
                        } else {
                            self.text[*self.text_len] = 0xC0 | (byte >> 6);
                            self.text[*self.text_len + 1] = 0x80 | (byte & 63);
                            *self.text_len += 2;
                        }
                    }
                }
                Some(26) => {
                    if std::str::from_utf8(bytes).is_err() || *self.text_len + bytes.len() > 8192 {
                        self.text_valid = false;
                    } else {
                        self.text[*self.text_len..*self.text_len + bytes.len()]
                            .copy_from_slice(bytes);
                        *self.text_len += bytes.len();
                    }
                }
                _ => self.text_valid = false,
            }
        }
        self.segment_start = end;
    }
    /// Finish prior text before recording a new ECI boundary/character set.
    fn control(&mut self, code: u16, assignment: u32) -> bool {
        self.flush_text();
        if !record_control(self.record, code, assignment) {
            return false;
        }
        if code == 927 {
            self.charset = Some(assignment);
        }
        if code != 927 || !matches!(assignment, 3 | 26) {
            self.text_valid = false;
        }
        true
    }
}

/// Retain an ECI event at the current payload offset and update the last charset.
fn record_control(record: &mut Pdf417Record, code: u16, assignment: u32) -> bool {
    if record.eci_control_count == 928 {
        return false;
    }
    let count = record.eci_control_count;
    record.eci_controls[count] = EciControl {
        offset: record.payload_len as u16,
        control: code,
        assignment,
    };
    record.eci_control_count += 1;
    if code == 927 {
        record.eci = Some(assignment);
    }
    true
}

/// Validate a Macro optional field without appending it to the main payload.
/// Numeric selectors start numeric mode; others start text mode. Empty/dangling
/// controls, invalid numeric sentinels and overflowing six-byte groups are rejected.
/// ECI controls remain metadata in encounter order under the original deadline.
fn validate_optional(
    words: &[u16],
    numeric_field: bool,
    record: &mut Pdf417Record,
    deadline: f64,
) -> Result<(), Pdf417Status> {
    if words.is_empty() {
        return Err(Pdf417Status::NotFound);
    }
    let mut mode = if numeric_field {
        Mode::Numeric
    } else {
        Mode::Text
    };
    let mut i = 0;
    let mut emitted = 0;
    let mut state = TextState::new();
    let mut digits = [0; 45];
    let mut pending = false;
    while i < words.len() {
        if expired(deadline) {
            return Err(Pdf417Status::Deadline);
        }
        let word = words[i];
        if word >= 900 {
            i += 1;
            match word {
                900 | 901 | 902 | 924 => {
                    if pending
                        || (matches!(mode, Mode::Text)
                            && matches!(state.shift, Some(Alphabet::Alpha)))
                    {
                        return Err(Pdf417Status::NotFound);
                    }
                    mode = match word {
                        900 => Mode::Text,
                        901 => Mode::Byte901,
                        902 => Mode::Numeric,
                        _ => Mode::Byte924,
                    };
                    if word == 900 {
                        state = TextState::new();
                    }
                    pending = word != 900;
                }
                913 => {
                    if !matches!(mode, Mode::Text) || i == words.len() || words[i] > 255 {
                        return Err(Pdf417Status::NotFound);
                    }
                    emitted += 1;
                    i += 1;
                }
                925 | 926 | 927 => {
                    let count = if word == 926 { 2 } else { 1 };
                    if i + count > words.len() || words[i..i + count].iter().any(|&v| v >= 900) {
                        return Err(Pdf417Status::NotFound);
                    }
                    let assignment = match word {
                        925 => 810900 + words[i] as u32,
                        926 => 900 * (words[i] as u32 + 1) + words[i + 1] as u32,
                        _ => words[i] as u32,
                    };
                    if !record_control(record, word, assignment) {
                        return Err(Pdf417Status::NotFound);
                    }
                    i += count;
                }
                _ => return Err(Pdf417Status::NotFound),
            }
            continue;
        }
        pending = false;
        match mode {
            Mode::Text => {
                emitted += state.symbol(word / 30).is_some() as usize;
                emitted += state.symbol(word % 30).is_some() as usize;
                i += 1;
                if state.invalid {
                    return Err(Pdf417Status::NotFound);
                }
            }
            Mode::Numeric => {
                let start = i;
                while i < words.len() && words[i] < 900 && i - start < 15 {
                    i += 1;
                }
                emitted += numeric(&words[start..i], &mut digits).ok_or(Pdf417Status::NotFound)?;
            }
            Mode::Byte901 | Mode::Byte924 => {
                let start = i;
                while i < words.len() && words[i] < 900 {
                    i += 1;
                }
                visit_byte_compaction(matches!(mode, Mode::Byte924), &words[start..i], deadline, |bytes| {
                    emitted += bytes.len();
                    true
                })?;
            }
        }
    }
    if emitted == 0
        || pending
        || (matches!(mode, Mode::Text) && matches!(state.shift, Some(Alphabet::Alpha)))
    {
        Err(Pdf417Status::NotFound)
    } else {
        Ok(())
    }
}

/// Parse the final Macro block: segment index, decimal file ID and unique fields.
/// Field selectors 0–6 may occur once each. Raw optional words are retained only
/// after validation; final-segment padding must consist solely of text latches.
fn macro_block(
    words: &[u16],
    index: &mut usize,
    record: &mut Pdf417Record,
    deadline: f64,
) -> Result<(), Pdf417Status> {
    if record.macro_present || *index + 2 > words.len() {
        return Err(Pdf417Status::NotFound);
    }
    let mut digits = [0; 45];
    let length = numeric(&words[*index..*index + 2], &mut digits).ok_or(Pdf417Status::NotFound)?;
    if length != 5 {
        return Err(Pdf417Status::NotFound);
    }
    let mut segment = 0;
    for &digit in &digits[..length] {
        segment = segment * 10 + (digit - b'0') as u32;
    }
    if segment > 99998 {
        return Err(Pdf417Status::NotFound);
    }
    record.macro_segment_index = segment;
    *index += 2;
    while *index < words.len() && words[*index] < 900 {
        if expired(deadline) {
            return Err(Pdf417Status::Deadline);
        }
        let word = words[*index];
        let offset = record.macro_file_id_len;
        if offset + 3 > record.macro_file_id.len() {
            return Err(Pdf417Status::NotFound);
        }
        record.macro_file_id[offset] = b'0' + (word / 100) as u8;
        record.macro_file_id[offset + 1] = b'0' + ((word / 10) % 10) as u8;
        record.macro_file_id[offset + 2] = b'0' + (word % 10) as u8;
        record.macro_file_id_len += 3;
        *index += 1;
    }
    if record.macro_file_id_len == 0 {
        return Err(Pdf417Status::NotFound);
    }
    let mut seen = 0u8;
    while *index < words.len() && words[*index] == 923 {
        let begin = *index;
        if begin + 2 >= words.len() {
            return Err(Pdf417Status::NotFound);
        }
        let selector = words[begin + 1];
        if selector > 6 || seen & (1 << selector) != 0 {
            return Err(Pdf417Status::NotFound);
        }
        seen |= 1 << selector;
        *index += 2;
        let start = *index;
        while *index < words.len() && words[*index] != 923 && words[*index] != 922 {
            *index += 1;
        }
        validate_optional(
            &words[start..*index],
            matches!(selector, 1 | 2 | 5 | 6),
            record,
            deadline,
        )?;
        let count = *index - begin;
        if record.macro_optional_count + count > 928 {
            return Err(Pdf417Status::NotFound);
        }
        let offset = record.macro_optional_count;
        record.macro_optional_fields[offset..offset + count].copy_from_slice(&words[begin..*index]);
        record.macro_optional_count += count;
    }
    if *index < words.len() && words[*index] == 922 {
        record.macro_last_segment = true;
        *index += 1;
    }
    // A macro block is the final stream item; only text padding may follow its terminator.
    if record.macro_last_segment {
        if words[*index..].iter().any(|&word| word != 900) {
            return Err(Pdf417Status::NotFound);
        }
        *index = words.len();
    } else if *index != words.len() {
        return Err(Pdf417Status::NotFound);
    }
    record.macro_present = true;
    Ok(())
}

trait StreamOutput {
    fn byte(&mut self, value: u8) -> bool;
    fn bytes(&mut self, values: &[u8]) -> bool;
    fn control(&mut self, code: u16, assignment: u32) -> bool;
    fn initialization(&mut self, index: usize) -> bool;
    fn macro_block(&mut self, words: &[u16], index: &mut usize, deadline: f64)
        -> Result<(), Pdf417Status>;
}

impl StreamOutput for Compactor<'_> {
    fn byte(&mut self, value: u8) -> bool { self.byte(value) }
    fn bytes(&mut self, values: &[u8]) -> bool { self.bytes(values) }
    fn control(&mut self, code: u16, assignment: u32) -> bool { self.control(code, assignment) }

    fn initialization(&mut self, index: usize) -> bool {
        if index != 1 || self.record.reader_initialization || self.record.payload_len != 0 {
            return false;
        }
        self.record.reader_initialization = true;
        true
    }

    fn macro_block(&mut self, words: &[u16], index: &mut usize, deadline: f64)
        -> Result<(), Pdf417Status>
    {
        self.flush_text();
        let control_start = self.record.eci_control_count;
        macro_block(words, index, self.record, deadline)?;
        if self.record.eci_controls[control_start..self.record.eci_control_count]
            .iter().any(|control| control.control != 927 || !matches!(control.assignment, 3 | 26))
        {
            self.text_valid = false;
        }
        Ok(())
    }
}

struct BasicChannel<'a> {
    output: &'a mut [u8],
    len: usize,
}

impl StreamOutput for BasicChannel<'_> {
    fn byte(&mut self, value: u8) -> bool { self.bytes(&[value]) }

    fn bytes(&mut self, values: &[u8]) -> bool {
        let end = self.len + values.len();
        let Some(target) = self.output.get_mut(self.len..end) else { return false };
        target.copy_from_slice(values);
        self.len = end;
        true
    }

    // A Basic Channel transmission cannot carry ECI or Macro metadata.
    fn control(&mut self, _: u16, _: u32) -> bool { false }
    fn initialization(&mut self, _: usize) -> bool { false }
    fn macro_block(&mut self, _: &[u16], _: &mut usize, _: f64) -> Result<(), Pdf417Status> {
        Err(Pdf417Status::NotFound)
    }
}

/// Expand an already delimited CC-B escape segment as a Basic Channel message.
/// Keep bytes verbatim, including NUL and backslash. ECI requires a different
/// transmission protocol, not silent removal or conversion to text.
pub(crate) fn compact_basic_channel(words: &[u16], bytes: &mut [u8], deadline: f64)
    -> Result<usize, Pdf417Status>
{
    let mut output = BasicChannel { output: bytes, len: 0 };
    match compact_stream(words, true, &mut output, deadline) {
        Pdf417Status::Accepted => Ok(output.len),
        status => Err(status),
    }
}

/// Also exposed within this module's tests to exercise malformed streams independent of RS.
/// Expand a validated data-word slice into counted bytes and optional strict text.
/// Micro starts in byte mode; other variants start in text mode. Latches, shifts,
/// ECI and Macro controls are checked before acceptance; numeric and byte groups
/// use bounded stack arrays. Caller owns clearing partial writes on failure.
/// Deadline is absolute perf-counter time and is checked again before publication.
pub(super) fn compact(
    words: &[u16],
    micro: bool,
    record: &mut Pdf417Record,
    text: &mut [u8; 8192],
    text_len: &mut usize,
    deadline: f64,
) -> Pdf417Status {
    if words.len() > 928 || words.iter().any(|&word| word > 928) {
        return Pdf417Status::NotFound;
    }
    let mut output = Compactor {
        record,
        text,
        text_len,
        segment_start: 0,
        charset: None,
        text_valid: true,
    };
    let status = compact_stream(words, micro, &mut output, deadline);
    if status != Pdf417Status::Accepted {
        return status;
    }
    output.flush_text();
    if !output.text_valid {
        output.text[..*output.text_len].fill(0);
        *output.text_len = 0;
    }
    output.record.has_text = output.text_valid;
    if expired(deadline) {
        return Pdf417Status::Deadline;
    }
    output.record.present = true;
    Pdf417Status::Accepted
}

fn compact_stream(words: &[u16], micro: bool, output: &mut impl StreamOutput, deadline: f64)
    -> Pdf417Status
{
    let mut mode = if micro { Mode::Byte901 } else { Mode::Text };
    let mut state = TextState::new();
    let mut index = 0;
    let mut numeric_digits = [0; 45];
    let mut pending = false;
    while index < words.len() {
        if expired(deadline) {
            return Pdf417Status::Deadline;
        }
        let word = words[index];
        if word >= 900 {
            if pending && matches!(word, 900 | 901 | 902 | 924 | 928) {
                return Pdf417Status::NotFound;
            }
            if matches!(mode, Mode::Text)
                && matches!(word, 900 | 901 | 902 | 924 | 928)
                && matches!(state.shift, Some(Alphabet::Alpha))
            {
                return Pdf417Status::NotFound;
            }
            index += 1;
            match word {
                900 => {
                    mode = Mode::Text;
                    state = TextState::new();
                }
                901 | 924 => {
                    mode = if word == 901 {
                        Mode::Byte901
                    } else {
                        Mode::Byte924
                    };
                    pending = true;
                }
                902 => {
                    mode = Mode::Numeric;
                    pending = true;
                }
                913 => {
                    if !matches!(mode, Mode::Text) || index == words.len() || words[index] > 255 {
                        return Pdf417Status::NotFound;
                    }
                    if !output.byte(words[index] as u8) {
                        return Pdf417Status::NotFound;
                    }
                    index += 1;
                }
                921 => {
                    if !output.initialization(index) {
                        return Pdf417Status::NotFound;
                    }
                }
                925 | 927 => {
                    if index == words.len() || words[index] >= 900 {
                        return Pdf417Status::NotFound;
                    }
                    let assignment = if word == 925 {
                        810900 + words[index] as u32
                    } else {
                        words[index] as u32
                    };
                    index += 1;
                    if !output.control(word, assignment) {
                        return Pdf417Status::NotFound;
                    }
                }
                926 => {
                    if index + 1 >= words.len() || words[index] >= 900 || words[index + 1] >= 900 {
                        return Pdf417Status::NotFound;
                    }
                    let assignment = 900 * (words[index] as u32 + 1) + words[index + 1] as u32;
                    index += 2;
                    if !output.control(word, assignment) {
                        return Pdf417Status::NotFound;
                    }
                }
                928 => {
                    if let Err(status) = output.macro_block(words, &mut index, deadline) {
                        return status;
                    }
                }
                _ => return Pdf417Status::NotFound,
            }
            continue;
        }
        pending = false;
        match mode {
            Mode::Text => {
                for value in [word / 30, word % 30] {
                    if let Some(byte) = state.symbol(value) {
                        if !output.byte(byte) {
                            return Pdf417Status::NotFound;
                        }
                    }
                }
                if state.invalid {
                    return Pdf417Status::NotFound;
                }
                index += 1;
            }
            Mode::Byte901 | Mode::Byte924 => {
                let begin = index;
                while index < words.len() && words[index] < 900 {
                    index += 1;
                }
                if let Err(status) = visit_byte_compaction(
                    matches!(mode, Mode::Byte924), &words[begin..index], deadline, |bytes| output.bytes(bytes),
                ) {
                    return status;
                }
            }
            Mode::Numeric => {
                let begin = index;
                while index < words.len() && words[index] < 900 && index - begin < 15 {
                    index += 1;
                }
                let Some(length) = numeric(&words[begin..index], &mut numeric_digits) else {
                    return Pdf417Status::NotFound;
                };
                if !output.bytes(&numeric_digits[..length]) {
                    return Pdf417Status::NotFound;
                }
            }
        }
    }
    if pending {
        return Pdf417Status::NotFound;
    }
    if matches!(mode, Mode::Text) && matches!(state.shift, Some(Alphabet::Alpha)) {
        return Pdf417Status::NotFound;
    }
    if expired(deadline) { Pdf417Status::Deadline } else { Pdf417Status::Accepted }
}
