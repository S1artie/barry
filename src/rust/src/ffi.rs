// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! ABI16 native transport and panic/borrow containment.
//! Callers own all pointed-to allocations and keep them live and exclusively
//! available throughout the synchronous call. Numeric range checks cannot prove
//! that arbitrary addresses are mapped, initialized or writable. All counted
//! input/output ranges and the live handle must be pairwise disjoint, even when
//! the caller believes an overlapping buffer will not be used. Helpers finish
//! before borrowed image/geometry storage can be released.
//! ABI16 exposes thirteen families. C records are detached snapshots,
//! not pointers into reusable decoder scratch. A contained
//! panic poisons the handle; only destruction remains supported.
use super::*;
use crate::databar::metadata as databar_metadata;
pub use crate::databar::metadata::PacketSpan as BarryDataBarPacketSpan;
use std::ffi::c_char;
use std::mem::{align_of, size_of};
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::ptr;

/// Copies the counted validated raw-byte prefix into zero-filled C storage.
fn counted_dm_payload(record: &PortableBarcode) -> [u8; 4096] {
    let mut output = [0; 4096];
    for index in 0..record.dm_payload_length as usize { output[index] = record.dm_payload[index] as u8; }
    output
}

/// Copy counted UTF8 bytes, including interior NUL, into a zero-filled ABI text array.
/// Oversize generated text is an invariant panic, never silent truncation.
fn counted_text(text: &str) -> [c_char; hanxin::MAX_TEXT_BYTES + 1] {
    assert!(text.len() <= hanxin::MAX_TEXT_BYTES, "generated barcode text exceeds ABI capacity");
    let mut output = [0 as c_char; hanxin::MAX_TEXT_BYTES + 1];
    for (target, source) in output.iter_mut().zip(text.bytes()) {
        *target = source as c_char;
    }
    output
}

/// Operation succeeded; inspect completion separately for partial results.
pub const BARRY_OK: i32 = 0;
/// Invalid request; valid owner remains reusable.
pub const BARRY_INVALID_ARGUMENT: i32 = 1;
/// Capacity preflight failed; out_count receives required capacity and no search runs.
pub const BARRY_OUTPUT_TOO_SMALL: i32 = 2;
/// Internal failure or poisoned owner; destroy rather than reuse it.
pub const BARRY_INTERNAL_ERROR: i32 = 3;
/// Known symbologies unsupported by this owner.
pub const BARRY_UNSUPPORTED_SYMBOLOGY: i32 = 4;
/// Fixed passes completed.
pub const BARRY_LOCALIZATION_COMPLETE: u32 = LocalizationStop::Complete as u32;
/// Original call deadline reached.
pub const BARRY_LOCALIZATION_DEADLINE: u32 = LocalizationStop::Deadline as u32;
/// Region/result cap reached.
pub const BARRY_LOCALIZATION_REGION_LIMIT: u32 = LocalizationStop::RegionLimit as u32;
/// Internal fixed work cap reached.
pub const BARRY_LOCALIZATION_WORK_LIMIT: u32 = LocalizationStop::WorkLimit as u32;
/// Native symbology ID for ordinary Compact and Full Aztec Code.
pub const BARRY_AZTEC: u32 = Symbology::Aztec as u32;
/// Native symbology ID for MaxiCode.
pub const BARRY_MAXICODE: u32 = Symbology::MaxiCode as u32;
/// Native symbology ID for all GS1 DataBar layouts and their linked components.
pub const BARRY_GS1_DATABAR: u32 = Symbology::Gs1DataBar as u32;
/// Native symbology ID for AIM DotCode.
pub const BARRY_DOTCODE: u32 = Symbology::DotCode as u32;
/// Native symbology ID for EAN/UPC.
pub const BARRY_EAN_UPC: u32 = Symbology::EanUpc as u32;
/// Native symbology ID for Standard ITF, IATA 2 of 5 and ITF-14.
pub const BARRY_ITF: u32 = Symbology::Itf as u32;
/// Han Xin interoperability-profile family.
pub const BARRY_HAN_XIN: u32 = Symbology::HanXin as u32;

/// By-value C selection; all ten words are validated before processing.
#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct BarrySymbologySelection {
    /// Enabled family bits.
    pub enabled: u32,
    /// Enabled EAN/UPC subtype bits.
    pub ean_upc_subtypes: u32,
    /// Supplement policy applied only in decoding.
    pub supplement_policy: u32,
    /// Enabled ITF subtype bits.
    pub itf_subtypes: u32,
    /// Inclusive minimum ITF digit count; zero is unrestricted.
    pub itf_min_length: i32,
    /// Inclusive maximum ITF digit count; -1 is unbounded.
    pub itf_max_length: i32,
    /// Enabled QR subtype bits.
    pub qr_subtypes: u32,
    /// Enabled PDF417 subtype bits.
    pub pdf417_subtypes: u32,
    /// Enabled DataBar subtype bits.
    pub databar_subtypes: u32,
    /// Read linked DataBar payloads (1), or keep the verified primary only (0).
    pub databar_read_linked_component: u32,
}

/// Opaque C handle. A caught panic poisons every operation except destruction.
/// Use sequentially on its creator thread, including destruction. Concurrent
/// free/use is invalid; this is not a reference-counted handle.
pub struct BarryScanner {
    scanner: Scanner,
    valid: bool,
}

/// C-layout QR metadata; ABSENT supplies sentinels for non-QR records.
/// Model 1 uses versions 1–14, Model 2 versions 1–40 and Micro QR versions
/// 1–4. Micro QR has masks 0–3 and no FNC1 or Structured Append. Level 4
/// is detection only, restricted to Micro M1 with zero corrections.
/// Second-position FNC1 indicators are 0–99, 165–190 or 197–222; otherwise
/// -1. Append is absent as index/parity -1 and count 0, or count 1–16,
/// index 0..count (exclusive), parity 0–255.
#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct BarryQRInfo {
/// QR symbol version (1–40); zero in absent C metadata.
    pub version: i32,
/// QR correction level encoded L=0, M=1, Q=2, H=3, detection only=4; -1 when absent.
    pub level: i32,
/// QR data-mask index 0–7; -1 when absent.
    pub mask: i32,
/// Number of codewords corrected by error correction, not a confidence score.
    pub corrected_codewords: i32,
/// FNC1 mode: 0 absent, 1 first position, 2 second position.
    pub fnc1: i32,
/// Application indicator; -1 when absent.
    pub application_indicator: i32,
/// Structured-append segment index; -1 when absent.
    pub sequence_index: i32,
/// Structured-append segment count; zero when absent.
    pub sequence_count: i32,
/// QR structured-append parity byte; -1 when absent.
    pub sequence_parity: i32,
/// Physical QR subtype (Model 1=1, Model 2=2, Micro QR=3); zero when absent.
    pub subtype: i32,
}

impl BarryQRInfo {
/// Absent QR metadata: version/count zero, optional indices/level/mask -1.
    pub const ABSENT: Self = Self { version: 0, level: -1, mask: -1,
        corrected_codewords: 0, fnc1: 0, application_indicator: -1,
        sequence_index: -1, sequence_count: 0, sequence_parity: -1, subtype: 0 };
}

/// C-layout Data Matrix controls; binary bytes are stored in BarryBarcode.
/// Layouts, ECI/text interpretation and append controls follow DataMatrixInfo.
/// Integer booleans are 0/1; has_text=0 requires text_length=0, not an empty
/// payload. Available empty text also has text_length=0. Dimensions include
/// borders and exclude quiet zones; corrections are 0–2178, macro_kind 0/5/6.
/// GS1 is true exactly for first-position FNC1. A second-position application
/// indicator is 66–91, 98–123 or 130–229; otherwise -1.
#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct BarryDataMatrixInfo {
/// Whether the decoded payload has a supported text representation.
    pub has_text: i32,
/// Symbol height in modules/rows, excluding quiet zone; zero in absent C metadata.
    pub rows: i32,
/// Symbol width in modules, including border but excluding quiet zone.
    pub columns: i32,
/// ECI assignment 0–999999, or -1 when absent (this field is not an Option).
    pub eci: i32,
/// Whether the Data Matrix payload uses GS1 interpretation.
    pub gs1: i32,
/// Number of codewords corrected by error correction, not a confidence score.
    pub corrected_codewords: i32,
/// Macro marker: 0 absent, 5 Macro 05, 6 Macro 06.
    pub macro_kind: i32,
/// Structured-append segment index; -1 when absent.
    pub sequence_index: i32,
/// Structured-append segment count; zero when absent.
    pub sequence_count: i32,
/// Structured-append file identifier; -1 when absent.
    pub sequence_file_id: i32,
/// Whether the Data Matrix reader-programming control is present.
    pub reader_programming: i32,
/// FNC1 position: 0 absent, 1 first, 2 second.
    pub fnc1_position: i32,
/// Application indicator; -1 when absent.
    pub application_indicator: i32,
}

impl BarryDataMatrixInfo {
/// Absent Data Matrix controls: dimensions/count zero and optional IDs -1.
    pub const ABSENT: Self = Self { has_text: 0, rows: 0, columns: 0, eci: -1, gs1: 0,
        corrected_codewords: 0, macro_kind: 0, sequence_index: -1, sequence_count: 0,
        sequence_file_id: -1, reader_programming: 0, fnc1_position: 0, application_indicator: -1 };
}

/// One C-layout ECI transition at a payload-byte offset.
/// Offsets are nondecreasing in encounter order and at most payload_length.
/// Valid control/assignment pairs are 927/0–899, 926/900–810899 and
/// 925/810900–811799; offsets count binary bytes, not Unicode characters.
#[repr(C)]
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct BarryPdf417ECI {
/// Zero-based payload-byte offset for this ECI control.
    pub offset: u32,
/// ECI control codeword 925, 926 or 927.
    pub control: u32,
/// Assignment in the control-specific range specified above.
    pub assignment: u32,
}

/// Fixed-capacity C-layout PDF417 metadata; only counted prefixes are meaningful.
/// Full/Compact uses logical rows 3–90, data-codeword columns 1–30 and level
/// 0–8 with parity 2<<level; rows*columns <=928 and >parity+1. Micro uses its
/// catalogued row/column/parity layout and level -1. Corrections <= parity.
/// Binary payload (0–4096 bytes) is authoritative; has_text=0 requires empty
/// text, not an empty payload, while available text may itself be empty.
/// At most 928 ECI controls follow BarryPdf417ECI. eci is the last charset
/// (927) assignment or -1; available text permits only charset controls 3/26.
/// Macro absence is index -1 and zero other Macro fields; presence has index
/// 0–99998 and 3–2784 ASCII file-ID bytes in groups 000–899, with at most 928
/// optional raw codewords each 0–928. No segment reassembly is performed.
/// All unused array tails are zero, including the extra file-ID terminator.
#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct BarryPdf417Info {
/// Whether the decoded payload has a supported text representation.
    pub has_text: i32,
/// Full, Compact or Micro PDF417 representation (C: 1, 2, 3; zero absent).
    pub variant: i32,
/// Logical symbol row count; zero absent, not physical height in modules.
    pub rows: i32,
/// Data-codeword columns excluding indicators; zero absent, not module width.
    pub columns: i32,
/// Full/Compact correction level 0–8; -1 for Micro or absent metadata.
    pub error_correction_level: i32,
/// Number of error-correction codewords in the symbol.
    pub error_correction_codewords: i32,
/// Number of codewords corrected by error correction, not a confidence score.
    pub corrected_codewords: i32,
/// Last charset ECI assignment, or -1 when no charset control was present.
    pub eci: i32,
/// Whether a reader-initialization control is present.
    pub reader_initialization: i32,
/// Fixed byte storage; only payload_length bytes are meaningful.
    pub payload: [u8; 4096],
/// Meaningful payload-byte count, at most 4096.
    pub payload_length: u32,
/// Counted ECI controls in encounter order; offsets refer to payload bytes.
    pub eci_controls: [BarryPdf417ECI; 928],
/// Meaningful ECI-control count, at most 928.
    pub eci_control_count: u32,
/// Macro segment index; -1 means no macro metadata.
    pub macro_segment_index: i32,
/// Boolean 0/1 last-Macro-segment flag; zero when Macro is absent.
    pub macro_last_segment: i32,
/// Counted canonical decimal file-ID text in fixed C storage.
    pub macro_file_id: [c_char; 2785],
/// Meaningful file-ID byte count, at most 2784; excludes terminator.
    pub macro_file_id_length: u32,
/// Fixed raw optional-codeword storage; use macro_optional_count.
    pub macro_optional_fields: [u16; 928],
/// Meaningful optional-codeword count, at most 928.
    pub macro_optional_count: u32,
}

impl BarryPdf417Info {
/// Absent PDF417 metadata: variant/counts zero and optional IDs/level -1.
    pub const ABSENT: Self = Self {
        has_text: 0, variant: 0, rows: 0, columns: 0, error_correction_level: -1,
        error_correction_codewords: 0, corrected_codewords: 0, eci: -1,
        reader_initialization: 0, payload: [0; 4096], payload_length: 0,
        eci_controls: [BarryPdf417ECI { offset: 0, control: 0, assignment: 0 }; 928],
        eci_control_count: 0, macro_segment_index: -1, macro_last_segment: 0,
        macro_file_id: [0; 2785], macro_file_id_length: 0,
        macro_optional_fields: [0; 928], macro_optional_count: 0,
    };
}

/// Copies only validated counted prefixes; native scratch tails never escape.
fn counted_pdf417_info(record: &PortableBarcode) -> BarryPdf417Info {
    let mut output = BarryPdf417Info::ABSENT;
    if record.symbology != "PDF417" { return output; }
    let p = record.pdf417.as_deref().expect("missing validated PDF417 metadata");
    output.has_text = i32::from(p.has_text);
    output.variant = match p.variant {
        Pdf417Variant::Full => 1, Pdf417Variant::Compact => 2, Pdf417Variant::Micro => 3,
    };
    output.rows = i32::from(p.rows);
    output.columns = i32::from(p.columns);
    output.error_correction_level = p.error_correction_level.map_or(-1, i32::from);
    output.error_correction_codewords = i32::from(p.error_correction_codewords);
    output.corrected_codewords = i32::from(p.corrected_codewords);
    output.eci = p.eci.map_or(-1, |assignment| assignment as i32);
    output.reader_initialization = i32::from(p.reader_initialization);
    output.payload[..p.payload_len].copy_from_slice(&p.payload[..p.payload_len]);
    output.payload_length = p.payload_len as u32;
    for (target, source) in output.eci_controls.iter_mut().zip(&p.eci_controls[..p.eci_control_count]) {
        *target = BarryPdf417ECI { offset: u32::from(source.offset),
            control: u32::from(source.control), assignment: source.assignment };
    }
    output.eci_control_count = p.eci_control_count as u32;
    if p.macro_present {
        output.macro_segment_index = p.macro_segment_index as i32;
        output.macro_last_segment = i32::from(p.macro_last_segment);
        for (target, source) in output.macro_file_id.iter_mut().zip(&p.macro_file_id[..p.macro_file_id_len]) {
            *target = *source as c_char;
        }
        output.macro_file_id_length = p.macro_file_id_len as u32;
        output.macro_optional_fields[..p.macro_optional_count]
            .copy_from_slice(&p.macro_optional_fields[..p.macro_optional_count]);
        output.macro_optional_count = p.macro_optional_count as u32;
    }
    output
}

/// A counted Aztec ECI entry. Offsets refer to decoded payload bytes.
#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct BarryAztecECI {
    /// Position in the payload, including a possible end-of-payload transition.
    pub offset: u32,
    /// Charset assignment, including unsupported assignments.
    pub assignment: u32,
}

/// Counted ordinary Aztec data; unused byte and control tails are zero.
#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct BarryAztecInfo {
    /// Payload immediately followed by the structured-append identifier.
    pub payload: [u8; 8192],
    /// Number of payload bytes, exclusive of the identifier.
    pub payload_length: u32,
    /// Number of identifier bytes immediately after the payload.
    pub sequence_id_length: u32,
    /// Whether a strict text interpretation is available.
    pub has_text: u32,
    /// Whether this is Compact (rather than Full) Aztec.
    pub compact: u32,
    /// Layer count, 1..4 for Compact and 1..32 for Full.
    pub layers: u32,
    /// Number of data codewords.
    pub data_codewords: u32,
    /// Correction count for the payload stream.
    pub corrected_codewords: u32,
    /// Correction count for the mode message.
    pub mode_corrected_codewords: u32,
    /// Number of ordered ECI entries.
    pub eci_count: u32,
    /// Whether first-position FNC1 was present.
    pub gs1: u32,
    /// Whether the symbol carries the reader-initialization flag.
    pub reader_initialization: u32,
    /// Zero-based append index, or -1 when not part of a sequence.
    pub sequence_index: i32,
    /// Append part count, or zero when not part of a sequence.
    pub sequence_count: u32,
    /// Counted ECI entries in encounter order.
    pub eci_controls: [BarryAztecECI; 1664],
}

/// Counted MaxiCode ECI transition at a payload-byte offset.
#[repr(C)]
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct BarryMaxiCodeECI {
    /// Offset in the exact byte message (including its end).
    pub offset: u32,
    /// Assignment 0..999999, including unsupported charsets.
    pub assignment: u32,
}

/// Exact MaxiCode message and metadata. Counted storage has zero unused tails.
#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct BarryMaxiCodeInfo {
    /// Independent message bytes, not the carrier fields or re-encoded text.
    pub payload: [u8; 144],
    /// Number of message bytes.
    pub payload_length: u32,
    /// Whether the common UTF-8 text is available (possibly empty).
    pub has_text: u32,
    /// Mode 2..6; mode 6 data is inert.
    pub mode: u32,
    /// Count of postal bytes; zero outside modes 2 and 3.
    pub postal_code_length: u32,
    /// Exact postal value, preserving zeroes and spaces.
    pub postal_code: [u8; 9],
    /// Three ASCII country digits when mode is 2 or 3.
    pub country_code: [u8; 3],
    /// Three ASCII service digits when mode is 2 or 3.
    pub service_class: [u8; 3],
    /// Changed six-bit primary words.
    pub primary_corrected_codewords: u32,
    /// Changed six-bit words summed across both secondary blocks.
    pub secondary_corrected_codewords: u32,
    /// Zero-based append index or −1 when absent.
    pub sequence_index: i32,
    /// Append count 2..8, or zero.
    pub sequence_count: u32,
    /// Number of ECI changes in the array.
    pub eci_count: u32,
    /// Ordered ECI offsets and assignments.
    pub eci_controls: [BarryMaxiCodeECI; 144],
}

/// Maximum separately transmitted DataBar packets.
pub const BARRY_DATABAR_MAX_PACKETS: usize = databar_metadata::MAX_PACKET_COUNT;
/// Maximum bytes in the single packed bank shared by the packets.
pub const BARRY_DATABAR_MAX_PACKET_BYTES: usize = databar_metadata::MAX_PACKET_BYTES;

/// Counted DataBar metadata. Primary and ordinary secondary are ranges of
/// the common text; separate packet spans index packed bytes, not that text.
#[repr(C)]
#[derive(Clone, Copy)]
pub struct BarryDataBarInfo {
    /// Layout code 1–7, in DataBarLayout order.
    pub layout: u8,
    /// Physical primary data rows, excluding all separators and upper rows.
    pub data_rows: u8,
    /// 0 standalone, 1 linked unread, 2 CC-A, 3 CC-B.
    pub linkage: u8,
    /// Number of live packet descriptors.
    pub packet_count: u8,
    /// Number of primary bytes from the start of the counted text.
    pub primary_length: u16,
    /// Supplementary offset in common text, zero if absent.
    pub secondary_offset: u16,
    /// Total live extent in `packet_bytes`.
    pub packet_bytes_length: u16,
    /// Reserved; zero.
    pub reserved: u16,
    /// Ordered, adjacent, counted packet spans. Inactive spans are zero.
    pub packets: [BarryDataBarPacketSpan; BARRY_DATABAR_MAX_PACKETS],
    /// Exact extra bytes, including binary controls; inactive tail is zero.
    pub packet_bytes: [u8; BARRY_DATABAR_MAX_PACKET_BYTES],
}

/// One ordered DotCode charset change at a counted payload-byte offset.
#[repr(C)]
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct BarryDotCodeECI {
    pub offset: u32,
    pub assignment: u32,
}

/// Exact DotCode bytes and physical/control metadata. Unused counted tails are zero.
#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct BarryDotCodeInfo {
    pub payload: [u8; dotcode::MAX_BYTES],
    pub macro_format: [u8; 2],
    pub payload_length: u32,
    pub has_text: u32,
    pub rows: u32,
    pub columns: u32,
    pub mask: u32,
    pub corrected_codewords: u32,
    pub gs1: u32,
    pub reader_programming: u32,
    pub sequence_index: u32,
    pub sequence_count: u32,
    pub eci_count: u32,
    pub eci_controls: [BarryDotCodeECI; dotcode::MAX_ECI],
}

/// Exact EAN/UPC subtype and the counted suffix length in common text.
#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct BarryEanUpcInfo {
    /// 1 EAN-13, 2 EAN-8, 3 UPC-A, 4 UPC-E.
    pub subtype: u8,
    /// Zero absent, otherwise 2 or 5 ASCII digits.
    pub supplement_length: u8,
}

/// Exact physical ITF subtype.
#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct BarryItfInfo {
    /// 1 Standard, 2 IATA 2 of 5, 3 ITF-14.
    pub subtype: u8,
}

const _: () = {
    assert!(size_of::<BarryDataBarInfo>() <= size_of::<BarryAztecInfo>());
    assert!(align_of::<BarryDataBarInfo>() <= align_of::<BarryAztecInfo>());
    assert!(size_of::<BarryDataBarPacketSpan>() == 6 && size_of::<BarryDataBarInfo>() == 720);
    assert!(size_of::<BarryDotCodeInfo>() <= size_of::<BarryAztecInfo>());
    assert!(align_of::<BarryDotCodeInfo>() <= align_of::<BarryAztecInfo>());
    assert!(size_of::<BarryDotCodeECI>() == 8 && size_of::<BarryDotCodeInfo>() == 9612);
    assert!(size_of::<BarryEanUpcInfo>() == 2 && align_of::<BarryEanUpcInfo>() == 1);
    assert!(size_of::<BarryItfInfo>() == 1 && align_of::<BarryItfInfo>() == 1);
    assert!(size_of::<BarrySymbologySelection>() == 40 && align_of::<BarrySymbologySelection>() == 4);
    assert!(std::mem::offset_of!(BarrySymbologySelection, qr_subtypes) == 24);
    assert!(std::mem::offset_of!(BarrySymbologySelection, pdf417_subtypes) == 28);
    assert!(std::mem::offset_of!(BarrySymbologySelection, databar_subtypes) == 32);
    assert!(std::mem::offset_of!(BarrySymbologySelection, databar_read_linked_component) == 36);
    assert!(size_of::<BarryQRInfo>() == 40 && align_of::<BarryQRInfo>() == 4);
    assert!(std::mem::offset_of!(BarryQRInfo, subtype) == 36);
    assert!(size_of::<BarryHanXinECI>() == 8 && align_of::<BarryHanXinECI>() == 4);
    assert!(size_of::<BarryHanXinInfo>() == 25268 && align_of::<BarryHanXinInfo>() == 4);
    assert!(std::mem::offset_of!(BarryHanXinInfo, eci_controls) == 7860);
    assert!(size_of::<BarryFormatInfo>() == size_of::<BarryHanXinInfo>());
    let (size, offset) = match align_of::<BarryBarcode>() {
        4 => (42624, 17356),
        8 => (42632, 17360),
        _ => panic!("unexpected C record alignment"),
    };
    assert!(size_of::<BarryBarcode>() == size);
    assert!(std::mem::offset_of!(BarryBarcode, format_info) == offset);
};

/// One ECI assignment at a byte offset, including possible end of payload.
#[repr(C)]
#[derive(Clone, Copy, Default, PartialEq, Eq)]
pub struct BarryHanXinECI {
    pub offset: u16,
    pub assignment: u32,
}

/// Fixed-capacity Han Xin bytes and independently counted controls.
#[repr(C)]
#[derive(Clone, Copy)]
pub struct BarryHanXinInfo {
    pub payload: [u8; hanxin::MAX_BYTES],
    pub payload_length: u32,
    pub has_text: u32,
    pub version: u32,
    pub level: u32,
    pub mask: u32,
    pub corrected_codewords: u32,
    pub gs1: u32,
    pub eci_count: u32,
    pub eci_controls: [BarryHanXinECI; hanxin::MAX_ECI],
}

/// Native-aligned final union of BarryBarcode; the symbology ID selects its arm.
#[repr(C)]
#[derive(Clone, Copy)]
pub union BarryFormatInfo {
    /// PDF417 evidence (or its absent sentinel) for IDs 5..7 and 10..13.
    pub pdf417_info: BarryPdf417Info,
    /// Ordinary Aztec evidence for ID 14.
    pub aztec_info: BarryAztecInfo,
    /// MaxiCode evidence for ID 15.
    pub maxicode_info: BarryMaxiCodeInfo,
    /// GS1 DataBar evidence for ID 16.
    pub data_bar_info: BarryDataBarInfo,
    /// DotCode evidence for ID 17.
    pub dotcode_info: BarryDotCodeInfo,
    /// EAN/UPC evidence for ID 18.
    pub ean_upc_info: BarryEanUpcInfo,
    /// ITF evidence for ID 19.
    pub itf_info: BarryItfInfo,
    /// Han Xin evidence for ID 20.
    pub han_xin_info: BarryHanXinInfo,
}

fn counted_format_info(record: &PortableBarcode) -> BarryFormatInfo {
    if record.symbology == "HAN_XIN" {
        let han = record.han_xin.as_deref().expect("missing validated Han Xin metadata");
        let symbol = han.symbol.expect("missing validated Han Xin symbol");
        let mut output: BarryFormatInfo = unsafe { std::mem::zeroed() };
        let info = unsafe { &mut output.han_xin_info };
        let bytes = han.payload.bytes();
        info.payload[..bytes.len()].copy_from_slice(bytes);
        info.payload_length = bytes.len() as u32;
        info.has_text = u32::from(han.has_text);
        info.version = u32::from(symbol.version);
        info.level = u32::from(symbol.level);
        info.mask = u32::from(symbol.mask);
        info.corrected_codewords = u32::from(han.corrected_codewords);
        info.gs1 = u32::from(han.payload.gs1());
        info.eci_count = han.payload.eci().len() as u32;
        for (target, source) in info.eci_controls.iter_mut().zip(han.payload.eci()) {
            *target = BarryHanXinECI { offset: source.offset, assignment: source.assignment };
        }
        return output;
    }
    if record.symbology == "ITF" {
        let itf = record.itf_info.expect("missing validated ITF metadata");
        let mut output: BarryFormatInfo = unsafe { std::mem::zeroed() };
        output.itf_info = BarryItfInfo { subtype: itf.subtype as u8 };
        return output;
    }
    if record.symbology == "EAN_UPC" {
        let retail = record.ean_upc_info.expect("missing validated EAN/UPC metadata");
        let mut output: BarryFormatInfo = unsafe { std::mem::zeroed() };
        output.ean_upc_info = BarryEanUpcInfo {
            subtype: retail.subtype as u8,
            supplement_length: retail.supplement_length,
        };
        return output;
    }
    if record.symbology == "DOTCODE" {
        let dot = record.dotcode.as_deref().expect("missing validated DotCode metadata");
        let mut output: BarryFormatInfo = unsafe { std::mem::zeroed() };
        let info = unsafe { &mut output.dotcode_info };
        let bytes = dot.payload.bytes();
        info.payload[..bytes.len()].copy_from_slice(bytes);
        info.macro_format = dot.payload.macro_format.unwrap_or_default();
        info.payload_length = bytes.len() as u32;
        info.has_text = u32::from(dot.has_text);
        info.rows = u32::from(dot.rows);
        info.columns = u32::from(dot.columns);
        info.mask = u32::from(dot.mask);
        info.corrected_codewords = u32::from(dot.corrected_codewords);
        info.gs1 = u32::from(dot.payload.gs1);
        info.reader_programming = u32::from(dot.payload.reader_programming);
        info.sequence_index = u32::from(dot.payload.sequence_index.unwrap_or_default());
        info.sequence_count = u32::from(dot.payload.sequence_count.unwrap_or_default());
        info.eci_count = dot.payload.eci().len() as u32;
        for (target, source) in info.eci_controls.iter_mut().zip(dot.payload.eci()) {
            *target = BarryDotCodeECI { offset: u32::from(source.offset), assignment: source.assignment };
        }
        return output;
    }
    if record.symbology == "GS1_DATABAR" {
        let m = record.databar.as_deref().expect("missing validated DataBar metadata");
        let mut output: BarryFormatInfo = unsafe { std::mem::zeroed() };
        let info = unsafe { &mut output.data_bar_info };
        info.layout = m.header.layout;
        info.data_rows = m.header.data_rows;
        info.linkage = m.header.linkage;
        info.primary_length = m.header.primary_length;
        info.secondary_offset = m.header.secondary_offset;
        info.packet_count = m.count;
        info.packet_bytes_length = m.bytes_len;
        info.packet_bytes[..m.payload().len()].copy_from_slice(m.payload());
        info.packets[..m.spans().len()].copy_from_slice(m.spans());
        return output;
    }
    if record.symbology == "MAXICODE" {
        let m = record.maxicode.as_deref().expect("missing validated MaxiCode metadata");
        // Clearing the largest arm also clears every unused byte in the union.
        let mut output: BarryFormatInfo = unsafe { std::mem::zeroed() };
        let info = unsafe { &mut output.maxicode_info };
        let bytes = m.payload.bytes();
        info.payload[..bytes.len()].copy_from_slice(bytes);
        info.payload_length = bytes.len() as u32;
        info.has_text = u32::from(m.has_text);
        info.mode = u32::from(m.mode);
        if let Some(carrier) = m.carrier {
            info.postal_code_length = carrier.postal_len as u32;
            info.postal_code[..carrier.postal_len].copy_from_slice(&carrier.postal[..carrier.postal_len]);
            info.country_code = carrier.country;
            info.service_class = carrier.service;
        }
        info.primary_corrected_codewords = u32::from(m.primary_corrected);
        info.secondary_corrected_codewords = u32::from(m.secondary_corrected);
        info.sequence_index = m.payload.sequence_index;
        info.sequence_count = m.payload.sequence_count;
        info.eci_count = m.payload.eci().len() as u32;
        for (target, source) in info.eci_controls.iter_mut().zip(m.payload.eci()) {
            *target = BarryMaxiCodeECI { offset: source.offset, assignment: source.assignment };
        }
        return output;
    }
    if record.symbology != "AZTEC" {
        return BarryFormatInfo { pdf417_info: counted_pdf417_info(record) };
    }
    let aztec = record.aztec.as_deref().filter(|a| a.mode.is_some())
        .expect("missing validated Aztec metadata");
    let mode = aztec.mode.unwrap();
    let bytes = aztec.payload_bytes();
    let id = aztec.sequence_id_bytes();
    assert!(bytes.len() + id.len() <= 8192 && aztec.eci.len() <= 1664);
    let mut payload = [0; 8192];
    payload[..bytes.len()].copy_from_slice(bytes);
    payload[bytes.len()..bytes.len() + id.len()].copy_from_slice(id);
    let mut eci_controls = [BarryAztecECI { offset: 0, assignment: 0 }; 1664];
    for (target, source) in eci_controls.iter_mut().zip(&aztec.eci) {
        *target = BarryAztecECI { offset: source.offset, assignment: source.assignment };
    }
    BarryFormatInfo { aztec_info: BarryAztecInfo {
        payload, payload_length: bytes.len() as u32, sequence_id_length: id.len() as u32,
        has_text: u32::from(aztec.has_text), compact: u32::from(mode.compact),
        layers: u32::from(mode.layers), data_codewords: u32::from(mode.data_words),
        corrected_codewords: u32::from(aztec.corrections),
        mode_corrected_codewords: u32::from(mode.mode_corrections),
        eci_count: aztec.eci.len() as u32, gs1: u32::from(aztec.gs1),
        reader_initialization: u32::from(mode.reader_initialization),
        sequence_index: aztec.sequence_index, sequence_count: aztec.sequence_count,
        eci_controls,
    } }
}

/// C snapshot in caller-provided storage with fixed-capacity text and binary banks.
/// Bounds are nonempty and image-clipped. Corners are finite, unclipped,
/// clockwise from minimum (y,x), in pixels with x right and y down.
/// Format-specific text alphabets/limits follow Barcode. All counted text,
/// binary and metadata tails are zero; snapshots survive reuse/destruction.
#[repr(C)]
#[derive(Clone, Copy)]
pub struct BarryBarcode {
/// Counted UTF-8 bytes; NUL/controls may occur before text_length.
/// text[text_length..13057] is zero. Unavailable matrix text is empty.
    pub text: [c_char; hanxin::MAX_TEXT_BYTES + 1],
/// UTF-8 byte count, at most 13056 for Han Xin; other family limits are unchanged.
    pub text_length: u32,
/// Canonical format identifier (C uses the numeric Symbology discriminant).
    pub symbology: u32,
/// Left image-coordinate bound in pixels (inclusive).
    pub left: u32,
/// Top image-coordinate bound in pixels (inclusive).
    pub top: u32,
/// Right image-coordinate bound in pixels (exclusive).
    pub right: u32,
/// Bottom image-coordinate bound in pixels (exclusive).
    pub bottom: u32,
/// Four unclipped finite x,y pairs, clockwise from minimum (y,x); x right/y down.
    pub corners: [f64; 8],
/// Supporting physical lines: 2..=scanlines for linear; matrix formats use 1.
    pub votes: u32,
/// Tested linear scanlines, at most 21; matrix formats use zero.
    pub scanlines: u32,
/// Finite nonnegative dimensionless recognition residual, not calibrated confidence.
    pub fit_error: f64,
/// QR-only metadata; absent for other formats.
    pub qr_info: BarryQRInfo,
/// Exact Data Matrix bytes; only dm_payload_length bytes are meaningful, tail zero.
    pub dm_payload: [u8; 4096],
/// Meaningful Data Matrix payload-byte count, at most 4096.
    pub dm_payload_length: u32,
/// Data Matrix control metadata; ABSENT for other formats.
    pub dm_info: BarryDataMatrixInfo,
/// Format-selected payload and control metadata.
    pub format_info: BarryFormatInfo,
}

/// Returns validated Han Xin evidence borrowed from the record, or null.
///
/// # Safety
/// A nonnull aligned address must designate a readable tag. For Han Xin it
/// must designate a live record with initialized Han Xin and common fields.
/// The record must outlive the returned pointer and must not be mutated during use.
#[no_mangle]
pub unsafe extern "C" fn barry_barcode_han_xin(record: *const BarryBarcode) -> *const BarryHanXinInfo {
    if record.is_null() || !aligned(record) || memory_range(record, 1).is_none()
        || unsafe { (*record).symbology } != BARRY_HAN_XIN
    {
        return ptr::null();
    }
    let record = unsafe { &*record };
    let info = unsafe { &record.format_info.han_xin_info };
    let bytes = info.payload_length as usize;
    let controls = info.eci_count as usize;
    let text = record.text_length as usize;
    if !(1..=84).contains(&info.version) || !(1..=4).contains(&info.level)
        || info.mask > 3 || info.has_text > 1 || info.gs1 > 1
        || (info.has_text == 0 && text != 0) || (info.gs1 != 0 && controls != 0)
        || record.votes != 1 || record.scanlines != 0
        || bytes > info.payload.len() || controls > info.eci_controls.len()
        || text >= record.text.len()
    {
        return ptr::null();
    }
    let parity = hanxin::check_words(info.version as u8, info.level as u8);
    if parity.is_none_or(|limit| info.corrected_codewords as usize > limit)
        || record.text[text..].iter().any(|&byte| byte != 0)
        || info.payload[bytes..].iter().any(|&byte| byte != 0)
        || info.eci_controls[controls..].iter().any(|&eci| eci != BarryHanXinECI::default())
    {
        return ptr::null();
    }
    let mut previous = 0;
    for eci in &info.eci_controls[..controls] {
        if eci.offset < previous || usize::from(eci.offset) > bytes || eci.assignment > 999999 {
            return ptr::null();
        }
        previous = eci.offset;
    }
    let utf8 = unsafe { std::slice::from_raw_parts(record.text.as_ptr().cast::<u8>(), text) };
    if std::str::from_utf8(utf8).is_err() {
        return ptr::null();
    }
    info
}

/// Returns a borrowed pointer to active EAN/UPC evidence with valid counted text.
///
/// # Safety
/// A nonnull aligned pointer must address a live readable record; for ID 18,
/// the EAN/UPC arm and counted text must be initialized. Keep the record
/// immutable and live while using the returned pointer.
#[no_mangle]
pub unsafe extern "C" fn barry_barcode_ean_upc(record: *const BarryBarcode) -> *const BarryEanUpcInfo {
    if record.is_null() || !aligned(record) || memory_range(record, 1).is_none() {
        return ptr::null();
    }
    if unsafe { (*record).symbology } != BARRY_EAN_UPC {
        return ptr::null();
    }
    let info = unsafe { &(*record).format_info.ean_upc_info };
    let Some(subtype) = EanUpcSubtype::from_id(info.subtype) else {
        return ptr::null();
    };
    let length = unsafe { (*record).text_length } as usize;
    if !matches!(info.supplement_length, 0 | 2 | 5)
        || length != subtype.primary_len() + usize::from(info.supplement_length)
    {
        return ptr::null();
    }
    let text = unsafe { std::slice::from_raw_parts(ptr::addr_of!((*record).text).cast::<u8>(), length) };
    if !(EanUpcInfo { subtype, supplement_length: info.supplement_length }).valid_bytes(text) {
        return ptr::null();
    }
    info
}

/// Returns a borrowed pointer to active ITF evidence with valid counted digits.
///
/// # Safety
/// A nonnull aligned pointer must address a live readable record; for ID 19,
/// the ITF arm and counted text must be initialized. Keep the record immutable
/// and live while using the returned pointer.
#[no_mangle]
pub unsafe extern "C" fn barry_barcode_itf(record: *const BarryBarcode) -> *const BarryItfInfo {
    if record.is_null() || !aligned(record) || memory_range(record, 1).is_none() {
        return ptr::null();
    }
    if unsafe { (*record).symbology } != BARRY_ITF {
        return ptr::null();
    }
    let info = unsafe { &(*record).format_info.itf_info };
    let Some(subtype) = ItfSubtype::from_id(info.subtype) else {
        return ptr::null();
    };
    let length = unsafe { (*record).text_length } as usize;
    if length > 128 {
        return ptr::null();
    }
    let text = unsafe { std::slice::from_raw_parts(ptr::addr_of!((*record).text).cast::<u8>(), length) };
    if !(ItfInfo { subtype }).valid_bytes(text) {
        return ptr::null();
    }
    info
}

/// Returns a borrowed pointer to valid DataBar evidence or null. The record's
/// owner, not the scanner, controls the lifetime of the returned pointer.
///
/// # Safety
/// A nonnull aligned pointer must point to a live readable record; for ID 16
/// the DataBar arm and all counted storage must be initialized. No concurrent
/// mutation or deallocation is allowed during access or while the result lives.
#[no_mangle]
pub unsafe extern "C" fn barry_barcode_data_bar(record: *const BarryBarcode) -> *const BarryDataBarInfo {
    if record.is_null() || !aligned(record) || memory_range(record, 1).is_none() {
        return ptr::null();
    }
    let record = unsafe { &*record };
    if record.symbology != BARRY_GS1_DATABAR || !(2..=21).contains(&record.scanlines)
        || !(2..=record.scanlines).contains(&record.votes)
    {
        return ptr::null();
    }
    let info = unsafe { &record.format_info.data_bar_info };
    let text_len = record.text_length as usize;
    let count = usize::from(info.packet_count);
    let bytes_len = usize::from(info.packet_bytes_length);
    if text_len > databar_metadata::MAX_TEXT_BYTES || count > info.packets.len()
        || bytes_len > info.packet_bytes.len() || info.reserved != 0
        || record.text[text_len..].iter().any(|&byte| byte != 0)
        || info.packet_bytes[bytes_len..].iter().any(|&byte| byte != 0)
        || info.packets[count..].iter().any(|span| *span != BarryDataBarPacketSpan::default())
    {
        return ptr::null();
    }
    let text = unsafe { std::slice::from_raw_parts(record.text.as_ptr().cast::<u8>(), text_len) };
    let header = databar_metadata::Header { layout: info.layout, data_rows: info.data_rows,
        linkage: info.linkage, primary_length: info.primary_length, secondary_offset: info.secondary_offset };
    if databar_metadata::validate(header, text, &info.packets[..count], &info.packet_bytes[..bytes_len]).is_none() {
        return ptr::null();
    }
    info
}

/// Returns a borrowed pointer to validated DotCode evidence, or null.
///
/// # Safety
/// A nonnull aligned pointer must point to a live readable record; for ID 17
/// the DotCode arm and arrays must be initialized. The record must not be
/// mutated or deallocated while the returned pointer is used.
#[no_mangle]
pub unsafe extern "C" fn barry_barcode_dotcode(record: *const BarryBarcode) -> *const BarryDotCodeInfo {
    if record.is_null() || !aligned(record) || memory_range(record, 1).is_none() {
        return ptr::null();
    }
    let record = unsafe { &*record };
    if record.symbology != BARRY_DOTCODE || record.votes != 1 || record.scanlines != 0 {
        return ptr::null();
    }
    let info = unsafe { &record.format_info.dotcode_info };
    if info.rows > 200 || info.columns > 200 {
        return ptr::null();
    }
    let Some(data) = dotcode::data_words(info.rows as u16, info.columns as u16) else {
        return ptr::null();
    };
    let text_len = record.text_length as usize;
    let byte_len = info.payload_length as usize;
    let eci_count = info.eci_count as usize;
    let has_macro = info.macro_format != [0; 2];
    if text_len > dotcode::MAX_TEXT_BYTES || byte_len > info.payload.len()
        || eci_count > info.eci_controls.len() || info.mask > 3
        || info.corrected_codewords as usize > 3 + data / 2
        || info.has_text > 1 || info.gs1 > 1 || info.reader_programming > 1
        || (has_macro && (!info.macro_format.iter().all(u8::is_ascii_digit)
            || info.gs1 != 0 || info.reader_programming != 0))
        || (info.gs1 != 0 && info.reader_programming != 0)
        || !((info.sequence_index == 0 && info.sequence_count == 0)
            || ((2..=35).contains(&info.sequence_count) && (1..=info.sequence_count).contains(&info.sequence_index)))
        || record.text[text_len..].iter().any(|&byte| byte != 0)
        || info.payload[byte_len..].iter().any(|&byte| byte != 0)
        || info.eci_controls[eci_count..].iter().any(|eci| *eci != BarryDotCodeECI::default())
    {
        return ptr::null();
    }
    let controls = &info.eci_controls[..eci_count];
    let mut previous = 0;
    for control in controls {
        let offset = control.offset as usize;
        if offset < previous || offset > byte_len || control.assignment > dotcode::MAX_ECI_ASSIGNMENT {
            return ptr::null();
        }
        previous = offset;
    }
    let bytes = unsafe { std::slice::from_raw_parts(record.text.as_ptr().cast::<u8>(), text_len) };
    let Ok(mut text) = std::str::from_utf8(bytes) else { return ptr::null() };
    let mut available = true;
    let mut exact = true;
    let mut cursor = 0;
    let mut assignment = None;
    for (end, next) in controls.iter().map(|eci| (eci.offset as usize, Some(eci.assignment)))
        .chain(std::iter::once((byte_len, None)))
    {
        let segment = &info.payload[cursor..end];
        if !segment.is_empty() {
            let (interpretable, remainder) = match assignment {
                None => {
                    let ascii = segment.is_ascii();
                    (ascii, std::str::from_utf8(segment).ok().and_then(|segment| text.strip_prefix(segment)))
                }
                Some(3) => {
                    let mut chars = text.chars();
                    let matches = segment.iter().all(|&byte| chars.next() == Some(char::from(byte)));
                    (true, matches.then(|| chars.as_str()))
                }
                Some(26) => match std::str::from_utf8(segment) {
                    Ok(segment) => (true, text.strip_prefix(segment)),
                    Err(_) => (false, None),
                },
                _ => (false, None),
            };
            available &= interpretable;
            if let Some(remainder) = remainder { text = remainder; } else { exact = false; }
        }
        cursor = end;
        assignment = next;
    }
    if available != (info.has_text == 1)
        || (available && (!exact || !text.is_empty()))
        || (!available && text_len != 0)
    {
        return ptr::null();
    }
    info
}

/// C-layout image-pixel body geometry; decoding reads corners, not bounds.
/// Output bounds are nonempty and image-clipped; corners are finite/unclipped,
/// clockwise from minimum (y,x). Supplied corners may lie outside the image and
/// use either winding/start, but must follow a strictly convex perimeter with
/// area >1e-9 square pixels; supplied bounds are ignored.
#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct BarryRegion {
/// Left image-coordinate bound in pixels (inclusive).
    pub left: u32,
/// Top image-coordinate bound in pixels (inclusive).
    pub top: u32,
/// Right image-coordinate bound in pixels (exclusive).
    pub right: u32,
/// Bottom image-coordinate bound in pixels (exclusive).
    pub bottom: u32,
/// Four x,y image-pixel pairs, x right/y down; see the input/output rules above.
    pub corners: [f64; 8],
}

/// C-layout caller-inclusive execution metrics.
#[repr(C)]
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct BarryExecutionInfo {
/// CPU availability captured for the execution allocation.
    pub available_cpus: u32,
/// Maximum algorithm participants including the caller.
    pub participant_limit: u32,
/// Initialized process-wide helper capacity shared among owners, not a private pool.
    pub pool_helpers: u32,
/// Distinct participants observed doing work in this call.
    pub participants_used: u32,
/// Peak simultaneous participants observed in this call.
    pub peak_participants: u32,
}

impl From<ExecutionInfo> for BarryExecutionInfo {
    fn from(info: ExecutionInfo) -> Self {
        Self {
            available_cpus: u32::try_from(info.available_cpus).expect("CPU count exceeds C ABI"),
            participant_limit: u32::try_from(info.participant_limit).expect("participant limit exceeds C ABI"),
            pool_helpers: u32::try_from(info.pool_helpers).expect("helper count exceeds C ABI"),
            participants_used: u32::try_from(info.participants_used).expect("participant count exceeds C ABI"),
            peak_participants: u32::try_from(info.peak_participants).expect("peak count exceeds C ABI"),
        }
    }
}

/// Returns native C ABI version 16; no owner or image is needed.
#[no_mangle]
pub extern "C" fn barry_abi_version() -> u32 {
    16
}

/// Returns options contract version 6, independently of ABI version.
#[no_mangle]
pub extern "C" fn barry_options_contract_version() -> u32 {
    OPTIONS_CONTRACT_VERSION
}

/// Returns all thirteen native C family bits.
#[no_mangle]
pub extern "C" fn barry_supported_symbologies() -> u32 {
    SymbologySet::ALL.bits()
}

/// Returns monotonic seconds in the native process clock domain, not Unix time.
/// Capture before wrapper validation for original_entry_seconds; never pass Java nanoTime directly.
#[no_mangle]
pub extern "C" fn barry_clock_now() -> f64 {
    perf_counter()
}

/// Allocates a creator-thread-confined scanner; zero participants selects Auto.
/// Positive limits include caller and must not exceed available CPUs. Returns null on failure.
/// Destroy once with barry_scanner_free; construction is outside image budgets.
#[no_mangle]
pub extern "C" fn barry_scanner_new(max_participants: u32) -> *mut BarryScanner {
    catch_unwind(AssertUnwindSafe(|| {
        let scanner = Scanner::try_with_execution_options(
            ExecutionOptions { max_participants: max_participants as usize }).ok()?;
        Some(Box::into_raw(Box::new(BarryScanner { scanner, valid: true })))
    })).ok().flatten().unwrap_or(ptr::null_mut())
}

/// Select captured native seconds for zero; otherwise preserve a finite positive
/// caller entry no later than capture, without restarting its elapsed budget.
fn original_entry(captured: f64, supplied: f64) -> Result<f64, i32> {
    if supplied == 0.0 {
        Ok(captured)
    } else if supplied.is_finite() && supplied > 0.0 && supplied <= captured {
        Ok(supplied)
    } else {
        Err(BARRY_INVALID_ARGUMENT)
    }
}

/// Validates all ten words, distinguishing unknown input from unsupported families.
fn requested_symbologies(selection: BarrySymbologySelection, supported: SymbologySet)
    -> Result<SymbologySelection, i32>
{
    let requested = SymbologySelection::from_words(
        selection.enabled, selection.ean_upc_subtypes, selection.supplement_policy,
        selection.itf_subtypes, selection.itf_min_length, selection.itf_max_length,
        selection.qr_subtypes, selection.pdf417_subtypes, selection.databar_subtypes,
        selection.databar_read_linked_component,
    ).ok_or(BARRY_INVALID_ARGUMENT)?;
    resolve_symbologies(Some(requested), supported).map_err(|error| match error {
        ScanError::UnsupportedSymbologies => BARRY_UNSUPPORTED_SYMBOLOGY,
        _ => BARRY_INVALID_ARGUMENT,
    })
}

/// Reports allocation without admitting image work.
///
/// Returns OK on success, INVALID_ARGUMENT for invalid pointers/ranges, and
/// INTERNAL_ERROR for a poisoned owner or contained query failure. Independently
/// valid execution storage is zeroed before validation. This query performs no
/// inference and does not reset the preceding call's activity metrics.
/// # Safety
/// The handle is live/exclusive; execution is a valid, aligned writable record
/// disjoint from the handle. Invalid arbitrary addresses remain caller error.
#[no_mangle]
pub unsafe extern "C" fn barry_scanner_execution_info(
    scanner: *const BarryScanner, execution: *mut BarryExecutionInfo,
) -> i32 {
    let ranges = [memory_range(scanner, 1), memory_range(execution, 1)];
    let writable = !execution.is_null() && aligned(execution)
        && independently_writable(1, &ranges);
    if writable {
        unsafe { execution.write(BarryExecutionInfo::default()) };
    }
    if scanner.is_null() || !aligned(scanner) || !writable
        || !ranges.iter().all(Option::is_some) || !nonoverlapping(&ranges)
    {
        return BARRY_INVALID_ARGUMENT;
    }
    let handle = unsafe { &*scanner };
    if !handle.valid {
        return BARRY_INTERNAL_ERROR;
    }
    match catch_unwind(AssertUnwindSafe(|| handle.scanner.execution_info().into())) {
        Ok(info) => {
            unsafe { execution.write(info) };
            BARRY_OK
        }
        Err(_) => BARRY_INTERNAL_ERROR,
    }
}

/// Consumes the owner and drains helpers before releasing scratch; null is a no-op.
/// Panics are contained, but a consumed pointer is never valid again.
/// # Safety
/// `scanner` must be null or a live, exclusively used handle returned by
/// barry_scanner_new. It is consumed and must never be used or freed again.
#[no_mangle]
pub unsafe extern "C" fn barry_scanner_free(scanner: *mut BarryScanner) {
    if !scanner.is_null() {
        let _ = catch_unwind(AssertUnwindSafe(|| {
            drop(unsafe { Box::from_raw(scanner) });
        }));
    }
}

/// Checks numeric alignment only, not allocation validity.
fn aligned<T>(pointer: *const T) -> bool {
    (pointer as usize) % align_of::<T>() == 0
}

#[derive(Clone, Copy)]
struct MemoryRange {
    start: usize,
    end: usize,
}

impl MemoryRange {
    /// Test half-open byte intersection; empty or merely touching spans do not overlap.
    fn overlaps(self, other: Self) -> bool {
        self.start != self.end && other.start != other.end
            && self.start < other.end && other.start < self.end
    }
}

/// Computes a checked half-open byte range; never dereferences or proves provenance.
fn memory_range<T>(pointer: *const T, count: usize) -> Option<MemoryRange> {
    let bytes = count.checked_mul(size_of::<T>())?;
    if bytes > isize::MAX as usize {
        return None;
    }
    let start = pointer as usize;
    Some(MemoryRange { start, end: start.checked_add(bytes)? })
}

/// Permits scalar clearing only if its full range is disjoint from every other argument.
fn independently_writable(index: usize, ranges: &[Option<MemoryRange>]) -> bool {
    match ranges[index] {
        Some(range) => ranges.iter().enumerate().all(|(other_index, other)| {
            other_index == index || other.map_or(true, |other| !range.overlaps(other))
        }),
        None => false,
    }
}

/// Rejects every nonempty overlapping pair before Rust references or slices are created.
fn nonoverlapping(ranges: &[Option<MemoryRange>]) -> bool {
    for (index, range) in ranges.iter().enumerate() {
        if let Some(range) = range {
            for other in ranges[index + 1..].iter().flatten() {
                if range.overlaps(*other) {
                    return false;
                }
            }
        }
    }
    true
}

#[derive(Clone, Copy)]
struct ScalarOutputs {
    count: *mut usize,
    complete: *mut u8,
    stop: *mut u32,
    elapsed: *mut f64,
    // Absent only for geometry-only localization.
    localization: *mut f64,
    execution: *mut BarryExecutionInfo,
}

impl ScalarOutputs {
/// Clears validated scalar destinations after failure; record storage is not published.
    unsafe fn clear(self) {
        unsafe {
            self.count.write(0);
            self.complete.write(0);
            self.stop.write(0);
            self.elapsed.write(0.0);
            if !self.localization.is_null() {
                self.localization.write(0.0);
            }
            self.execution.write(BarryExecutionInfo::default());
        }
    }

/// Publishes only validated counts and records, measuring through the final scalar stores.
    unsafe fn finish(self, state: RunState, started: f64, budget_ms: u64, execution: ExecutionInfo) {
        unsafe {
            self.count.write(state.count);
            self.complete.write(u8::from(state.stop_reason == LocalizationStop::Complete));
            self.stop.write(state.stop_reason as u32);
            if !self.localization.is_null() {
                self.localization.write(state.localization_ms);
            }
            self.execution.write(execution.into());
            // The last scalar records time consumed by boundary validation,
            // search, record copying and the preceding metadata stores.
            let elapsed = (perf_counter() - started) * 1000.0;
            if budget_ms > 0 && elapsed >= budget_ms as f64 {
                self.complete.write(0);
                self.stop.write(BARRY_LOCALIZATION_DEADLINE);
            }
            self.elapsed.write(elapsed);
        }
    }
}

/// Establish checked ranges and independently clear writable scalar outputs.
///
/// No record output or input reference is created here. Each scalar can be
/// cleared only when its own alignment/range and nonoverlap checks succeed,
/// even if another argument later makes the overall request invalid.
///
/// # Safety
/// Numeric range checks cannot prove allocation provenance or mapped writable
/// storage. Every scalar actually cleared must still satisfy the caller's
/// valid-allocation obligation, including when the overall preflight fails.
unsafe fn preflight<T>(
    scanner: *mut BarryScanner, data: *const u8, data_len: usize,
    regions: *const BarryRegion, region_count: usize, out: *mut T, capacity: usize,
    outputs: ScalarOutputs, require_localization: bool,
) -> bool {
    let ranges = [
        memory_range(scanner, 1),
        memory_range(data, data_len),
        memory_range(regions, region_count),
        memory_range(out, capacity),
        memory_range(outputs.count, 1),
        memory_range(outputs.complete, 1),
        memory_range(outputs.stop, 1),
        memory_range(outputs.elapsed, 1),
        memory_range(outputs.localization, usize::from(require_localization)),
        memory_range(outputs.execution, 1),
    ];
    unsafe {
        if !outputs.count.is_null() && aligned(outputs.count) && independently_writable(4, &ranges) {
            outputs.count.write(0);
        }
        if !outputs.complete.is_null() && independently_writable(5, &ranges) {
            outputs.complete.write(0);
        }
        if !outputs.stop.is_null() && aligned(outputs.stop) && independently_writable(6, &ranges) {
            outputs.stop.write(0);
        }
        if !outputs.elapsed.is_null() && aligned(outputs.elapsed) && independently_writable(7, &ranges) {
            outputs.elapsed.write(0.0);
        }
        if require_localization && !outputs.localization.is_null() && aligned(outputs.localization)
            && independently_writable(8, &ranges)
        {
            outputs.localization.write(0.0);
        }
        if !outputs.execution.is_null() && aligned(outputs.execution)
            && independently_writable(9, &ranges)
        {
            outputs.execution.write(BarryExecutionInfo::default());
        }
    }
    !scanner.is_null() && aligned(scanner) && !data.is_null()
        && (region_count == 0 || !regions.is_null())
        && (regions.is_null() || aligned(regions))
        && (capacity == 0 || !out.is_null()) && (out.is_null() || aligned(out))
        && !outputs.count.is_null() && aligned(outputs.count)
        && !outputs.complete.is_null()
        && !outputs.stop.is_null() && aligned(outputs.stop)
        && !outputs.elapsed.is_null() && aligned(outputs.elapsed)
        && (!require_localization || (!outputs.localization.is_null() && aligned(outputs.localization)))
        && !outputs.execution.is_null() && aligned(outputs.execution)
        && ranges.iter().all(Option::is_some) && nonoverlapping(&ranges)
}

/// Synchronously scans into caller-provided records under ABI16.
/// Dimensions/stride follow the crate grayscale contract; final-row padding is
/// unnecessary. budget_ms=0 is unlimited; max_regions is 1–128. A zero family
/// mask is an explicit empty request. original_entry_seconds=0 captures entry here; a
/// positive value must be a finite nonfuture barry_clock_now sample.
/// Capacity must cover max_regions before search, otherwise OUTPUT_TOO_SMALL
/// reports that capacity in out_count. Null out is allowed only at zero capacity.
/// Successful output is a counted, detached prefix; deadline output may be partial.
/// Invalid requests do not poison the handle; internal panic does. All helper
/// activity is drained before return, even when the original deadline expires.
/// Positive u64 budgets retain their full range without a 1000-ms ceiling;
/// finite scans reserve the final 3 ms for finalization. A valid 1-ms call
/// validates then returns OK with zero records and DEADLINE. Family bit (ID-1)
/// selects each family (`0xfee70`=all), with separate QR, PDF417, DataBar,
/// EAN/UPC and ITF subtype bits, supplement policy and inclusive ITF digit bounds. Unknown values or
/// invalid bounds are INVALID_ARGUMENT even if the related family is disabled.
/// Known unsupported families are UNSUPPORTED_SYMBOLOGY.
/// Independently valid scalar/execution outputs are zeroed before validation.
/// For otherwise valid requests, insufficient capacity writes max_regions to
/// out_count, leaves other scalars zero and writes no records; preflight never
/// searches or mutates persistent scratch. Allocate once rather than rescanning.
/// OK returns actual out_count, complete=1 exactly for COMPLETE, and a stop code
/// from BARRY_LOCALIZATION_*. Deadline/region/work limits keep finished records.
/// elapsed_ms includes validation, waits, draining and copying against the same
/// original entry/budget. localization_ms is native union-of-active-localization
/// interval time, not entry-to-localization time; it excludes inactive waits.
/// Errors do not publish results; INTERNAL_ERROR poisons processing until free.
///
/// # Safety
/// scanner must be a live, exclusively used handle created by this library,
/// used on its creator thread. Keep every allocation live through return.
/// data is nonnull immutable storage covering data_len bytes; out covers
/// out_capacity writable BarryBarcode records and may be null only at zero
/// capacity. Every scalar and execution output is mandatory, aligned and
/// writable. The handle, complete image span, complete output span and each
/// scalar/execution destination are pairwise nonoverlapping. Counted byte sizes
/// must fit isize::MAX and address arithmetic must not overflow. Only scalar
/// outputs that independently satisfy alignment/range/nonoverlap checks are
/// cleared; overlapping/null/misaligned outputs are not written. Numeric checks
/// do not prove mapping, initialization, allocation validity or writability:
/// these remain caller obligations. See bindings/c/barry.h for the full C contract.
#[no_mangle]
pub unsafe extern "C" fn barry_scan_gray(
    scanner: *mut BarryScanner, data: *const u8, data_len: usize,
    width: u32, height: u32, stride: usize, budget_ms: u64,
    selection: BarrySymbologySelection, original_entry_seconds: f64, max_regions: u32,
    out: *mut BarryBarcode, out_capacity: usize, out_count: *mut usize,
    out_complete: *mut u8, out_stop_reason: *mut u32,
    out_elapsed_ms: *mut f64, out_localization_ms: *mut f64,
    execution: *mut BarryExecutionInfo,
) -> i32 {
    let captured = perf_counter();
    let outputs = ScalarOutputs { count: out_count, complete: out_complete,
        stop: out_stop_reason, elapsed: out_elapsed_ms, localization: out_localization_ms,
        execution };
    unsafe {
        c_decode(scanner, data, data_len, width, height, stride,
            CDecoding::Scan(ScanOptions { budget_ms, max_regions, symbologies: None }),
            out, out_capacity, outputs, captured, selection, original_entry_seconds)
    }
}

/// Geometry-only localization. See barry_scan_gray for safety requirements.
/// Uses the same image, selection, original-entry clock and capacity contract as
/// barry_scan_gray, with max_regions proposals and no decoding. Final timing
/// includes geometry copies; completion is not exhaustive scene coverage.
/// Status/scalar clearing/partial-result behavior is the same as barry_scan_gray.
/// Finite localization reserves 1 ms for output; valid 1-ms input returns an
/// empty deadline result after validation. No localization_ms output is present.
///
/// # Safety
/// All required outputs, including execution, must be independently writable
/// and disjoint from every input, output and the live exclusive handle.
#[no_mangle]
pub unsafe extern "C" fn barry_find_regions_gray(
    scanner: *mut BarryScanner, data: *const u8, data_len: usize,
    width: u32, height: u32, stride: usize, budget_ms: u64,
    selection: BarrySymbologySelection, original_entry_seconds: f64, max_regions: u32,
    out: *mut BarryRegion, out_capacity: usize, out_count: *mut usize,
    out_complete: *mut u8, out_stop_reason: *mut u32, out_elapsed_ms: *mut f64,
    execution: *mut BarryExecutionInfo,
) -> i32 {
    let captured = perf_counter();
    let outputs = ScalarOutputs { count: out_count, complete: out_complete,
        stop: out_stop_reason, elapsed: out_elapsed_ms, localization: ptr::null_mut(),
        execution };
    if !unsafe { preflight(scanner, data, data_len, ptr::null(), 0,
        out, out_capacity, outputs, false) }
        || validate_image(data_len, width, height, stride).is_err()
    {
        return BARRY_INVALID_ARGUMENT;
    }
    let started = match original_entry(captured, original_entry_seconds) {
        Ok(started) => started,
        Err(status) => return status,
    };
    let options = LocalizationOptions { budget_ms, max_regions, symbologies: None };
    if checked_budget(started, budget_ms).is_err() || validate_localization_options(options).is_err() {
        return BARRY_INVALID_ARGUMENT;
    }
    let handle = unsafe { &mut *scanner };
    if !handle.valid {
        return BARRY_INTERNAL_ERROR;
    }
    let requested = match requested_symbologies(selection, handle.scanner.supported_symbologies()) {
        Ok(requested) => requested,
        Err(status) => return status,
    };
    if out_capacity < max_regions as usize {
        unsafe { outputs.count.write(max_regions as usize) };
        return BARRY_OUTPUT_TOO_SMALL;
    }
    let outcome = catch_unwind(AssertUnwindSafe(|| {
        let pixels = unsafe { std::slice::from_raw_parts(data, data_len) };
        let state = handle.scanner.find_regions_until(pixels, width, height, stride,
            options, requested, localization_deadline(started, budget_ms));
        if state.count != 0 {
            let localizer = &handle.scanner.workspace.localizer;
            for index in 0..state.count {
                let record = localizer.slots.get(&handle.scanner.records, index as i64);
                validate_region(&record.borrow(), width, height);
            }
            for index in 0..state.count {
                let record = localizer.slots.get(&handle.scanner.records, index as i64);
                let region = own_region(&record.borrow());
                unsafe { out.add(index).write(BarryRegion {
                    left: region.left, top: region.top, right: region.right, bottom: region.bottom,
                    corners: region.corners,
                }) };
            }
        }
        unsafe { outputs.finish(state, started, budget_ms, handle.scanner.execution.execution_info()) };
        BARRY_OK
    }));
    c_outcome(handle, outcome, outputs)
}

/// Decodes counted supplied corners using scanner-retained decoder scratch only.
/// Up to 128 convex finite corner records are accepted, including zero. Bounds
/// are ignored; winding/start are canonicalized without clipping coordinates.
/// Output capacity must cover region_count before work; geometry validation
/// still occurs for an empty family mask. Timing includes copying and draining.
/// Each supplied perimeter is strictly convex with area >1e-9 square pixels;
/// every region is validated even if the deadline expired. Required capacity
/// is region_count, not a discovered count. Status, scalar clearing and deadline/
/// partial-result rules follow barry_scan_gray; localization_ms is always zero,
/// and finite decoding reserves 3 ms for finalization.
///
/// # Safety
/// In addition to barry_scan_gray's requirements, the counted input records
/// must be aligned, valid and disjoint from every other argument. `regions`
/// may be null exactly when its count is zero; no CNN is ever invoked.
#[no_mangle]
pub unsafe extern "C" fn barry_decode_regions_gray(
    scanner: *mut BarryScanner, data: *const u8, data_len: usize,
    width: u32, height: u32, stride: usize,
    regions: *const BarryRegion, region_count: usize, budget_ms: u64,
    selection: BarrySymbologySelection, original_entry_seconds: f64,
    out: *mut BarryBarcode, out_capacity: usize, out_count: *mut usize,
    out_complete: *mut u8, out_stop_reason: *mut u32,
    out_elapsed_ms: *mut f64, out_localization_ms: *mut f64,
    execution: *mut BarryExecutionInfo,
) -> i32 {
    let captured = perf_counter();
    let outputs = ScalarOutputs { count: out_count, complete: out_complete,
        stop: out_stop_reason, elapsed: out_elapsed_ms, localization: out_localization_ms,
        execution };
    unsafe {
        c_decode(scanner, data, data_len, width, height, stride,
            CDecoding::Supplied { regions, count: region_count, budget_ms },
            out, out_capacity, outputs, captured, selection, original_entry_seconds)
    }
}

#[derive(Clone, Copy)]
enum CDecoding {
    Scan(ScanOptions),
    Supplied { regions: *const BarryRegion, count: usize, budget_ms: u64 },
}

/// Shares capacity/geometry admission across scan and supplied decoding without intermediate result allocations.
unsafe fn c_decode(
    scanner: *mut BarryScanner, data: *const u8, data_len: usize,
    width: u32, height: u32, stride: usize, operation: CDecoding,
    out: *mut BarryBarcode, out_capacity: usize, outputs: ScalarOutputs, captured: f64,
    selection: BarrySymbologySelection, original_entry_seconds: f64,
) -> i32 {
    let (regions, region_count, budget_ms, required) = match operation {
        CDecoding::Scan(options) => (ptr::null(), 0, options.budget_ms, options.max_regions as usize),
        CDecoding::Supplied { regions, count, budget_ms } => (regions, count, budget_ms, count),
    };
    if !unsafe { preflight(scanner, data, data_len, regions, region_count,
        out, out_capacity, outputs, true) }
        || validate_image(data_len, width, height, stride).is_err()
        || validate_decoding_options(budget_ms, match operation {
            CDecoding::Scan(options) => options.max_regions,
            CDecoding::Supplied { .. } => 128,
        }).is_err()
        || region_count > 128
    {
        return BARRY_INVALID_ARGUMENT;
    }
    let started = match original_entry(captured, original_entry_seconds) {
        Ok(started) => started,
        Err(status) => return status,
    };
    if checked_budget(started, budget_ms).is_err() {
        return BARRY_INVALID_ARGUMENT;
    }
    // All geometry is validated before capacity preflight, without allocating
    // input lists or modifying persistent scratch or decoder/search state.
    for index in 0..region_count {
        let region = unsafe { &*regions.add(index) };
        if canonical_corners(&region.corners).is_err() {
            return BARRY_INVALID_ARGUMENT;
        }
    }
    let handle = unsafe { &mut *scanner };
    if !handle.valid {
        return BARRY_INTERNAL_ERROR;
    }
    let requested = match requested_symbologies(selection, handle.scanner.supported_symbologies()) {
        Ok(requested) => requested,
        Err(status) => return status,
    };
    if out_capacity < required {
        unsafe { outputs.count.write(required) };
        return BARRY_OUTPUT_TOO_SMALL;
    }
    let outcome = catch_unwind(AssertUnwindSafe(|| {
        let pixels = unsafe { std::slice::from_raw_parts(data, data_len) };
        let deadline = decoding_deadline(started, budget_ms);
        let state = match operation {
            CDecoding::Scan(options) =>
                handle.scanner.scan_until(pixels, width, height, stride, options, requested, deadline),
            CDecoding::Supplied { .. } => {
                for index in 0..region_count {
                    let region = unsafe { &*regions.add(index) };
                    let corners = canonical_corners(&region.corners)
                        .expect("prevalidated decoding geometry changed");
                    handle.scanner.inputs.set(&handle.scanner.records, index, &corners);
                }
                decode_until(&handle.scanner.records, &handle.scanner.execution,
                    &mut handle.scanner.workspace.decoder,
                    &handle.scanner.inputs, pixels, width, height, stride, region_count, deadline,
                    requested)
            }
        };
        if state.count != 0 {
            let decoder = &handle.scanner.workspace.decoder;
            // Validate the entire batch before publishing any record. C owns
            // final storage; no intermediate Vec or String copies.
            for index in 0..state.count {
                let record = decoder.slots.get(&handle.scanner.records, index as i64);
                validate_barcode(&record.borrow(), width, height);
            }
            for index in 0..state.count {
                let record = decoder.slots.get(&handle.scanner.records, index as i64);
                let record = record.borrow();
                let text = counted_text(&record.text);
                unsafe { out.add(index).write(BarryBarcode {
                    text,
                    text_length: record.text.len() as u32,
                    symbology: symbology_id(&record.symbology),
                    left: record.left as u32,
                    top: record.top as u32,
                    right: record.right as u32,
                    bottom: record.bottom as u32,
                    corners: std::array::from_fn(|i| record.corners[i]),
                    votes: record.votes as u32,
                    scanlines: record.scanlines as u32,
                    fit_error: record.fit_error,
                    qr_info: qr_metadata(&record).into(),
                    dm_payload: counted_dm_payload(&record),
                    dm_payload_length: record.dm_payload_length as u32,
                    dm_info: dm_metadata(&record).into(),
                    format_info: counted_format_info(&record),
                }) };
            }
        }
        unsafe { outputs.finish(state, started, budget_ms, handle.scanner.execution.execution_info()) };
        BARRY_OK
    }));
    c_outcome(handle, outcome, outputs)
}

/// Poisons a panicking handle and clears scalars; execution has unwound/drained before reuse is rejected.
fn c_outcome(
    handle: &mut BarryScanner, outcome: std::thread::Result<i32>, outputs: ScalarOutputs,
) -> i32 {
    match outcome {
        Ok(status) => status,
        Err(_) => {
            handle.valid = false;
            unsafe { outputs.clear() };
            BARRY_INTERNAL_ERROR
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const RETAIL_MASK: u32 = 1 << (BARRY_EAN_UPC - 1);
    const ITF_MASK: u32 = 1 << (BARRY_ITF - 1);

    const fn selection(enabled: u32) -> BarrySymbologySelection {
        BarrySymbologySelection { enabled, ean_upc_subtypes: 0xf, supplement_policy: 0,
            itf_subtypes: 0x7, itf_min_length: 0, itf_max_length: -1,
            qr_subtypes: 0x7, pdf417_subtypes: 0x3, databar_subtypes: 0x7f, databar_read_linked_component: 1 }
    }

    #[test]
    fn abi16_layout_matches_the_native_aligned_c_header() {
        use std::mem::offset_of;
        assert_eq!(offset_of!(BarrySymbologySelection, enabled), 0);
        assert_eq!(offset_of!(BarrySymbologySelection, ean_upc_subtypes), 4);
        assert_eq!(offset_of!(BarrySymbologySelection, supplement_policy), 8);
        assert_eq!(offset_of!(BarrySymbologySelection, itf_subtypes), 12);
        assert_eq!(offset_of!(BarrySymbologySelection, itf_min_length), 16);
        assert_eq!(offset_of!(BarrySymbologySelection, itf_max_length), 20);
        assert_eq!(offset_of!(BarrySymbologySelection, qr_subtypes), 24);
        assert_eq!(offset_of!(BarrySymbologySelection, pdf417_subtypes), 28);
        assert_eq!(offset_of!(BarrySymbologySelection, databar_subtypes), 32);
        assert_eq!(offset_of!(BarrySymbologySelection, databar_read_linked_component), 36);
        assert_eq!((size_of::<BarrySymbologySelection>(), align_of::<BarrySymbologySelection>()), (40, 4));
        assert_eq!(offset_of!(BarryQRInfo, sequence_parity), 32);
        assert_eq!(offset_of!(BarryQRInfo, subtype), 36);
        assert_eq!((size_of::<BarryQRInfo>(), align_of::<BarryQRInfo>()), (40, 4));
        assert_eq!(offset_of!(BarryEanUpcInfo, subtype), 0);
        assert_eq!(offset_of!(BarryEanUpcInfo, supplement_length), 1);
        assert_eq!(offset_of!(BarryFormatInfo, ean_upc_info), 0);
        assert_eq!(offset_of!(BarryItfInfo, subtype), 0);
        assert_eq!(offset_of!(BarryFormatInfo, itf_info), 0);
        assert_eq!((size_of::<BarryPdf417Info>(), align_of::<BarryPdf417Info>()), (19936, 4));
        assert_eq!((size_of::<BarryAztecECI>(), align_of::<BarryAztecECI>()), (8, 4));
        assert_eq!((size_of::<BarryAztecInfo>(), align_of::<BarryAztecInfo>()), (21556, 4));
        assert_eq!((size_of::<BarryMaxiCodeInfo>(), align_of::<BarryMaxiCodeInfo>()), (1348, 4));
        assert_eq!(offset_of!(BarryMaxiCodeInfo, postal_code), 160);
        assert_eq!(offset_of!(BarryMaxiCodeInfo, eci_controls), 196);
        assert_eq!(offset_of!(BarryDataBarInfo, packets), 12);
        assert_eq!(offset_of!(BarryDataBarInfo, packet_bytes), 336);
        assert_eq!(offset_of!(BarryDotCodeInfo, macro_format), 3685);
        assert_eq!(offset_of!(BarryDotCodeInfo, payload_length), 3688);
        assert_eq!(offset_of!(BarryDotCodeInfo, eci_controls), 3732);
        assert_eq!((size_of::<BarryFormatInfo>(), align_of::<BarryFormatInfo>()), (25268, 4));
        assert_eq!(offset_of!(BarryHanXinInfo, payload_length), 7828);
        assert_eq!(offset_of!(BarryHanXinECI, assignment), 4);
        assert_eq!(offset_of!(BarryFormatInfo, han_xin_info), 0);
        assert_eq!(offset_of!(BarryAztecInfo, payload_length), 8192);
        assert_eq!(offset_of!(BarryAztecInfo, eci_controls), 8244);
        let shift = if align_of::<f64>() == 8 { 0 } else { 4 };
        assert_eq!(offset_of!(BarryBarcode, corners), 13088 - shift);
        assert_eq!(offset_of!(BarryBarcode, qr_info), 13168 - shift);
        assert_eq!(offset_of!(BarryBarcode, dm_payload), 13208 - shift);
        assert_eq!(offset_of!(BarryBarcode, dm_info), 17308 - shift);
        assert_eq!(offset_of!(BarryBarcode, format_info), 17360 - shift);
        let size = if shift == 0 { 42632 } else { 42624 };
        assert_eq!((size_of::<BarryBarcode>(), align_of::<BarryBarcode>()), (size, align_of::<f64>()));
        assert_eq!(size_of::<[BarryBarcode; 2]>(), 2 * size);
    }

    #[test]
    fn han_xin_accessor_handles_counted_controls_and_rejects_malformed_arms() {
        let accessor = |record| unsafe { barry_barcode_han_xin(record) };
        assert!(accessor(ptr::null()).is_null());
        let mut record = std::mem::MaybeUninit::<BarryBarcode>::uninit();
        let raw = record.as_mut_ptr();
        unsafe { ptr::addr_of_mut!((*raw).symbology).write(BARRY_ITF) };
        assert!(accessor(raw).is_null());

        let mut record = sentinel();
        record.symbology = BARRY_HAN_XIN;
        record.text = counted_text("");
        record.text_length = 0;
        record.votes = 1;
        record.scanlines = 0;
        let mut info: BarryHanXinInfo = unsafe { std::mem::zeroed() };
        info.version = 4;
        info.level = 4;
        info.mask = 3;
        info.payload[..3].copy_from_slice(b"\0\xff\x1d");
        info.payload_length = 3;
        info.eci_count = 3;
        info.eci_controls[..3].copy_from_slice(&[
            BarryHanXinECI { offset: 0, assignment: 26 },
            BarryHanXinECI { offset: 0, assignment: 999999 },
            BarryHanXinECI { offset: 3, assignment: 3 },
        ]);
        record.format_info = BarryFormatInfo { han_xin_info: info };
        assert_eq!(accessor(&record), unsafe { ptr::addr_of!(record.format_info.han_xin_info) });
        for invalidate in [
            (|info: &mut BarryHanXinInfo| info.version = 85) as fn(&mut BarryHanXinInfo),
            |info| info.payload_length = 7828,
            |info| info.eci_count = 2177,
            |info| info.eci_controls[2].offset = 4,
            |info| info.eci_controls[1].assignment = 1000000,
            |info| info.eci_controls[0].offset = 1,
            |info| info.gs1 = 1,
            |info| info.corrected_codewords = 65535,
            |info| info.payload[3] = 1,
            |info| info.eci_controls[3].assignment = 26,
        ] {
            let mut bad = info;
            invalidate(&mut bad);
            record.format_info = BarryFormatInfo { han_xin_info: bad };
            assert!(accessor(&record).is_null());
        }
        record.format_info = BarryFormatInfo { han_xin_info: info };
        record.text = counted_text("unexpected");
        record.text_length = 10;
        assert!(accessor(&record).is_null());
    }

    #[test]
    fn ean_upc_accessor_validates_counted_text_and_checks_the_tag_first() {
        let accessor = |record| unsafe { barry_barcode_ean_upc(record) };
        assert!(accessor(ptr::null()).is_null());
        assert!(accessor(ptr::without_provenance(1)).is_null());
        assert!(accessor(ptr::without_provenance(usize::MAX & !(align_of::<BarryBarcode>() - 1))).is_null());

        let mut record = std::mem::MaybeUninit::<BarryBarcode>::uninit();
        let raw = record.as_mut_ptr();
        // No initialized union, text or other fields are needed for a foreign tag.
        unsafe { ptr::addr_of_mut!((*raw).symbology).write(BARRY_DOTCODE) };
        assert!(accessor(raw).is_null());

        let mut record = sentinel();
        record.symbology = BARRY_EAN_UPC;
        for (subtype, supplement_length, digits) in [
            (1, 2, "400638133393105"),
            (2, 0, "96385074"),
            (3, 5, "01234567890500003"),
            (4, 2, "0425261400"),
        ] {
            record.text = counted_text(digits);
            record.text_length = digits.len() as u32;
            let info = BarryEanUpcInfo { subtype, supplement_length };
            record.format_info.ean_upc_info = info;
            let active = accessor(&record);
            assert_eq!(active, unsafe { ptr::addr_of!(record.format_info.ean_upc_info) });
            assert_eq!(unsafe { *active }, info);
        }

        let valid = record;
        for bad in [
            BarryEanUpcInfo { subtype: 0, supplement_length: 2 },
            BarryEanUpcInfo { subtype: 5, supplement_length: 2 },
            BarryEanUpcInfo { subtype: 4, supplement_length: 1 },
            BarryEanUpcInfo { subtype: 4, supplement_length: 0 },
            BarryEanUpcInfo { subtype: 3, supplement_length: 2 },
        ] {
            record.format_info.ean_upc_info = bad;
            assert!(accessor(&record).is_null());
        }
        for length in [0, valid.text_length - 1, valid.text_length + 1, u32::MAX] {
            record = valid;
            record.text_length = length;
            assert!(accessor(&record).is_null());
        }
        for (offset, byte) in [(0, b'X'), (7, 0), (8, b'+'), (9, 0xff)] {
            record = valid;
            record.text[offset] = byte as c_char;
            assert!(accessor(&record).is_null());
        }
        for (subtype, digits) in [(1, "0123456789012"), (4, "24252614")] {
            record = valid;
            record.format_info.ean_upc_info = BarryEanUpcInfo { subtype, supplement_length: 0 };
            record.text = counted_text(digits);
            record.text_length = digits.len() as u32;
            assert!(accessor(&record).is_null());
        }
    }

    #[test]
    fn itf_accessor_checks_tag_subtype_and_counted_digits() {
        let accessor = |record| unsafe { barry_barcode_itf(record) };
        assert!(accessor(ptr::null()).is_null());
        assert!(accessor(ptr::without_provenance(1)).is_null());
        assert!(accessor(ptr::without_provenance(usize::MAX & !(align_of::<BarryBarcode>() - 1))).is_null());

        let mut uninit = std::mem::MaybeUninit::<BarryBarcode>::uninit();
        let raw = uninit.as_mut_ptr();
        unsafe { ptr::addr_of_mut!((*raw).symbology).write(BARRY_EAN_UPC) };
        assert!(accessor(raw).is_null());

        let mut record = sentinel();
        record.symbology = BARRY_ITF;
        for (subtype, digits, valid) in [
            (1, "001234", true), (1, "00123", false),
            (1, "00012345678906", true),
            (2, "00123", true), (2, "0", true), (2, "", false), (2, "1\0", false),
            (2, "１２", false), (2, " 00 ", false), (2, "10012345000017", true),
            (3, "10012345000017", true), (3, "10012345000018", false),
            (3, "1001234500017", false), (3, "1001234500001A", false), (3, "1001234500001\0", false),
            (1, "10012345000017", false), (3, "00123", false),
            (0, "00123", false), (4, "00123", false),
        ] {
            record.text = counted_text(digits);
            record.text_length = digits.len() as u32;
            let info = BarryItfInfo { subtype };
            record.format_info.itf_info = info;
            let active = accessor(&record);
            if valid {
                assert_eq!(active, unsafe { ptr::addr_of!(record.format_info.itf_info) });
                assert_eq!(unsafe { *active }, info);
            } else {
                assert!(active.is_null());
            }
        }
        for (subtype, length, valid) in [
            (1, 128, true), (1, 129, false), (1, 130, false), (2, 81, true), (2, 82, false),
        ] {
            record.text = counted_text(&"0".repeat(length));
            record.text_length = length as u32;
            record.format_info.itf_info = BarryItfInfo { subtype };
            assert_eq!(!accessor(&record).is_null(), valid);
        }
        record.text_length = u32::MAX;
        assert!(accessor(&record).is_null());
    }

    #[test]
    fn databar_accessor_validates_offsets_packets_and_inactive_storage() {
        let mut source = PortableBarcode::new();
        source.enable_databar();
        source.symbology.push_str("GS1_DATABAR");
        source.text.push_str("10ABC\u{1d}21123");
        let m = source.databar.as_deref_mut().unwrap();
        m.header = databar_metadata::Header { layout: 5, linkage: 3, data_rows: 1,
            primary_length: 5, secondary_offset: 6 };
        m.push("]e1", b"217777").unwrap();
        m.push("]e2", &[0, 0xff, 0x1d]).unwrap();
        let mut out: BarryBarcode = unsafe { std::mem::zeroed() };
        out.symbology = BARRY_GS1_DATABAR;
        out.votes = 2;
        out.scanlines = 3;
        out.text = counted_text(&source.text);
        out.text_length = source.text.len() as u32;
        out.format_info = counted_format_info(&source);
        let accessor = |record| unsafe { barry_barcode_data_bar(record) };
        assert!(accessor(ptr::null()).is_null());
        let first = accessor(&out);
        assert!(!first.is_null());
        let first = unsafe { &*first };
        assert_eq!(&first.packet_bytes[..9], b"217777\0\xff\x1d");
        assert_eq!(first.packets[1].offset, 6);
        assert_eq!(first.secondary_offset, 6);
        assert!(first.packet_bytes[9..].iter().all(|&byte| byte == 0));

        let mut literal = out;
        let text = "10ABC\u{1d}(21)2D-data";
        literal.text = counted_text(text);
        literal.text_length = text.len() as u32;
        assert!(!accessor(&literal).is_null());
        let text = "10ABC\u{1d}\u{1d}(21)2D-data";
        literal.text = counted_text(text);
        literal.text_length = text.len() as u32;
        assert!(accessor(&literal).is_null());

        let mut bad = out;
        bad.symbology = BARRY_MAXICODE;
        assert!(accessor(&bad).is_null());
        bad = out;
        bad.format_info.data_bar_info.secondary_offset = 5;
        assert!(accessor(&bad).is_null());
        bad = out;
        unsafe { bad.format_info.data_bar_info.packets[1].offset = 0; }
        assert!(accessor(&bad).is_null());
        bad = out;
        unsafe { bad.format_info.data_bar_info.packet_bytes[9] = 1; }
        assert!(accessor(&bad).is_null());
        bad = out;
        bad.format_info.data_bar_info.linkage = 2;
        assert!(accessor(&bad).is_null());
        bad = out;
        bad.format_info.data_bar_info.data_rows = 2;
        assert!(accessor(&bad).is_null());
    }

    #[test]
    fn dotcode_checked_arm_distinguishes_empty_segments_from_opaque_data() {
        let mut out: BarryBarcode = unsafe { std::mem::zeroed() };
        out.symbology = BARRY_DOTCODE;
        out.votes = 1;
        let info = unsafe { &mut out.format_info.dotcode_info };
        info.rows = 13;
        info.columns = 12;
        info.payload[..4].copy_from_slice(b"\0\xffA\0");
        info.payload_length = 4;
        info.eci_count = 1;
        info.eci_controls[0] = BarryDotCodeECI { offset: 0, assignment: 899 };
        let accessor = |record| unsafe { barry_barcode_dotcode(record) };
        assert!(accessor(ptr::null()).is_null());
        let ptr = accessor(&out);
        assert!(!ptr.is_null());
        assert_eq!(unsafe { &(&*ptr).payload[..4] }, b"\0\xffA\0");

        let mut bad = out;
        bad.symbology = Symbology::QrCode as u32;
        assert!(accessor(&bad).is_null());
        bad = out;
        unsafe { bad.format_info.dotcode_info.eci_controls[1].assignment = 3; }
        assert!(accessor(&bad).is_null());
        let info = unsafe { &mut out.format_info.dotcode_info };
        info.eci_count = 2;
        info.eci_controls[1] = BarryDotCodeECI { offset: 0, assignment: 3 };
        info.has_text = 1;
        out.text = counted_text("\0ÿA\0");
        out.text_length = 5;
        assert!(!accessor(&out).is_null());
        out.text[3] = b'B' as c_char;
        assert!(accessor(&out).is_null());
    }

    #[test]
    fn aztec_c_arm_owns_counted_payload_append_and_ordered_eci() {
        fn writer_record(name: &str) -> PortableBarcode {
            let grid = crate::aztec::tests::Grid::named(name);
            let mut decoder = crate::aztec::GridDecoder::new();
            let mode = grid.identify(&mut decoder);
            let corrected = decoder.decode(mode, |x, y| grid.at(x, y), f64::INFINITY).unwrap();
            let mut record = PortableBarcode::new();
            record.symbology = "AZTEC".into();
            record.enable_aztec();
            record.aztec.as_deref_mut().unwrap().set(mode, &decoder.payload, corrected);
            record
        }
        assert_eq!(BARRY_AZTEC, 14);
        let mut record = writer_record("append");
        let snapshot = counted_format_info(&record);
        let append = unsafe { &snapshot.aztec_info };
        assert_eq!((append.payload_length, append.sequence_id_length), (7, 4));
        assert_eq!(&append.payload[..11], b"BARRY42ID42");
        assert_eq!((append.sequence_index, append.sequence_count), (1, 4));
        assert!(append.payload[11..].iter().all(|&value| value == 0));
        record.clear_aztec();
        record.symbology = "CODE_128".into();
        assert_eq!(unsafe { counted_format_info(&record).pdf417_info }, BarryPdf417Info::ABSENT);
        let controls = counted_format_info(&writer_record("segmented-eci"));
        let eci = unsafe { &controls.aztec_info };
        assert_eq!(eci.eci_count, 3);
        assert_eq!(&eci.eci_controls[..3], &[
            BarryAztecECI { offset: 0, assignment: 3 },
            BarryAztecECI { offset: 1, assignment: 26 },
            BarryAztecECI { offset: 3, assignment: 3 },
        ]);
        assert!(eci.eci_controls[3..].iter().all(|entry| entry.offset == 0 && entry.assignment == 0));
        assert_eq!(&append.payload[..11], b"BARRY42ID42");
    }

    fn region() -> Region {
        Region { left: 100, top: 100, right: 0, bottom: 0,
            corners: [0.0, 0.0, 9.0, 0.0, 9.0, 9.0, 0.0, 9.0] }
    }

    fn handle() -> BarryScanner {
        BarryScanner { scanner: Scanner::with_execution_options(
            ExecutionOptions { max_participants: 1 }).unwrap(), valid: true }
    }

    fn sentinel() -> BarryBarcode {
        BarryBarcode { text: [42; 13057], text_length: 99, symbology: 5, left: 101, top: 102,
            right: 103, bottom: 104, corners: [105.0; 8], votes: 106,
            scanlines: 107, fit_error: 108.0, qr_info: BarryQRInfo::ABSENT,
            dm_payload: [42; 4096], dm_payload_length: 99, dm_info: BarryDataMatrixInfo::ABSENT,
            format_info: BarryFormatInfo { pdf417_info: BarryPdf417Info::ABSENT } }
    }

    fn assert_sentinel(record: &BarryBarcode) {
        assert_record_eq(record, &sentinel());
    }

    fn assert_record_eq(record: &BarryBarcode, expected: &BarryBarcode) {
        assert_eq!((record.text_length, record.symbology, record.left, record.top, record.right, record.bottom),
            (expected.text_length, expected.symbology, expected.left, expected.top, expected.right, expected.bottom));
        assert_eq!(record.text, expected.text);
        assert_eq!(record.corners, expected.corners);
        assert_eq!((record.votes, record.scanlines, record.fit_error), (expected.votes, expected.scanlines, expected.fit_error));
        assert_eq!(record.qr_info, expected.qr_info);
        assert_eq!(record.dm_payload, expected.dm_payload);
        assert_eq!(record.dm_payload_length, expected.dm_payload_length);
        assert_eq!(record.dm_info, expected.dm_info);
        if record.symbology == BARRY_EAN_UPC {
            assert_eq!(unsafe { record.format_info.ean_upc_info },
                unsafe { expected.format_info.ean_upc_info });
        } else if record.symbology == BARRY_ITF {
            assert_eq!(unsafe { record.format_info.itf_info },
                unsafe { expected.format_info.itf_info });
        } else {
            assert!(matches!(record.symbology, 5..=7 | 10..=13));
            assert_eq!(unsafe { &record.format_info.pdf417_info },
                unsafe { &expected.format_info.pdf417_info });
        }
    }

    struct Outputs {
        records: [BarryBarcode; 2],
        count: usize,
        complete: u8,
        stop: u32,
        elapsed: f64,
        localization: f64,
        execution: BarryExecutionInfo,
    }

    impl Outputs {
        fn new() -> Self {
            Self { records: [sentinel(); 2], count: 99, complete: 99, stop: 99,
                elapsed: 99.0, localization: 99.0,
                execution: BarryExecutionInfo { available_cpus: 99, participant_limit: 99,
                    pool_helpers: 99, participants_used: 99, peak_participants: 99 } }
        }

        fn scalars(&mut self) -> ScalarOutputs {
            ScalarOutputs { count: &mut self.count, complete: &mut self.complete,
                stop: &mut self.stop, elapsed: &mut self.elapsed,
                localization: &mut self.localization, execution: &mut self.execution }
        }

        fn assert_cleared(&self) {
            assert_eq!(self.count, 0);
            assert_eq!(self.complete, 0);
            assert_eq!(self.stop, 0);
            assert_eq!(self.elapsed, 0.0);
            assert_eq!(self.localization, 0.0);
            assert_eq!(self.execution, BarryExecutionInfo::default());
            self.records.iter().for_each(assert_sentinel);
        }

        unsafe fn call(
            &mut self, handle: *mut BarryScanner, operation: u8, budget_ms: u64,
            selection: BarrySymbologySelection, entry: f64,
        ) -> i32 {
            let pixels = [255; 100];
            let supplied = BarryRegion { left: 0, top: 0, right: 9, bottom: 9,
                corners: region().corners };
            unsafe {
                match operation {
                    0 => barry_scan_gray(handle, pixels.as_ptr(), pixels.len(), 10, 10, 10,
                        budget_ms, selection, entry, 2, self.records.as_mut_ptr(), 2, &mut self.count,
                        &mut self.complete, &mut self.stop, &mut self.elapsed,
                        &mut self.localization, &mut self.execution),
                    1 => {
                        // This operation has no localization scalar.
                        self.localization = 0.0;
                        barry_find_regions_gray(handle, pixels.as_ptr(), pixels.len(), 10, 10, 10,
                            budget_ms, selection, entry, 2, self.records.as_mut_ptr().cast(), 2,
                            &mut self.count, &mut self.complete, &mut self.stop, &mut self.elapsed,
                            &mut self.execution)
                    }
                    2 => barry_decode_regions_gray(handle, pixels.as_ptr(), pixels.len(), 10, 10, 10,
                        &supplied, 1, budget_ms, selection, entry, self.records.as_mut_ptr(), 2,
                        &mut self.count, &mut self.complete, &mut self.stop, &mut self.elapsed,
                        &mut self.localization, &mut self.execution),
                    _ => panic!("unknown test operation"),
                }
            }
        }
    }

    #[test]
    fn code128_counted_utf8_preserves_controls_and_capacity() {
        let payload = " 00\0\n\"\\\u{1d}éÿ ";
        validate_text(payload, "CODE_128");
        let text = counted_text(payload);
        let bytes: Vec<u8> = text.iter().map(|value| *value as u8).collect();
        assert_eq!(&bytes[..payload.len()], payload.as_bytes());
        assert!(bytes[payload.len()..].iter().all(|value| *value == 0));
        let maximum = "ÿ".repeat(128);
        validate_text(&maximum, "CODE_128");
        assert_eq!(counted_text(&maximum)[256], 0);
        for invalid in ["x".repeat(257), "ÿ".repeat(129), "😀".to_owned()] {
            assert!(catch_unwind(|| validate_text(&invalid, "CODE_128")).is_err());
        }
        assert!(catch_unwind(|| counted_text(&"x".repeat(13057))).is_err());
    }

    #[test]
    fn additive_linear_ids_validate_exact_payloads() {
        for (kind, symbology, text) in [
            (6, "CODE_39", " 00AZ-. $/+% "),
            (7, "CODE_93", "\0\n\r\t\u{1b}\u{7f} 001"),
            (19, "ITF", "0000"),
            (19, "ITF", "10012345000018"),
            (19, "ITF", "10012345000017"),
            (19, "ITF", "00123"),
            (19, "ITF", "0"),
        ] {
            assert_eq!(symbology_id(symbology), kind);
            validate_text(text, symbology);
            let counted = counted_text(text);
            let bytes: Vec<u8> = counted.iter().map(|value| *value as u8).collect();
            assert_eq!(&bytes[..text.len()], text.as_bytes());
            assert!(bytes[text.len()..].iter().all(|value| *value == 0));
        }
        for (symbology, text) in [
            ("CODE_39", "A".repeat(64)), ("CODE_93", "\0".repeat(120)),
            ("ITF", "0".repeat(128)),
        ] {
            validate_text(&text, symbology);
        }
        for (symbology, text) in [
            ("CODE_39", ""), ("CODE_39", "*"), ("CODE_39", "a"),
            ("CODE_39", "A\0"), ("CODE_39", "é"),
            ("CODE_93", ""), ("CODE_93", "é"), ("CODE_93", "\u{80}"),
        ] {
            assert!(catch_unwind(|| validate_text(text, symbology)).is_err());
        }
        for (symbology, text) in [
            ("CODE_39", "A".repeat(65)), ("CODE_93", "A".repeat(121)),
        ] {
            assert!(catch_unwind(|| validate_text(&text, symbology)).is_err());
        }
        assert!(catch_unwind(|| symbology_id("CODE_11")).is_err());
        assert!(catch_unwind(|| symbology_id("ITF_14")).is_err());
    }

    #[test]
    fn qr_id_counted_text_and_capacity_do_not_widen_linear_payloads() {
        assert_eq!(symbology_id("QR_CODE"), 10);
        for payload in ["".to_owned(), "00\0\n\r\t\u{1d}é😀漢字".repeat(100),
                        "😀".repeat(2048)] {
            validate_text(&payload, "QR_CODE");
            let text = counted_text(&payload);
            let bytes: Vec<u8> = text.iter().map(|value| *value as u8).collect();
            assert_eq!(&bytes[..payload.len()], payload.as_bytes());
            assert!(bytes[payload.len()..].iter().all(|value| *value == 0));
        }
        assert!(catch_unwind(|| validate_text(&"x".repeat(8193), "QR_CODE")).is_err());
        for payload in ["".to_owned(), "x".repeat(257), "😀".to_owned()] {
            assert!(catch_unwind(|| validate_text(&payload, "CODE_128")).is_err());
        }
    }

    #[test]
    fn datamatrix_counted_binary_metadata_and_owned_snapshot() {
        let mut record = PortableBarcode::new();
        record.symbology = "DATA_MATRIX".into();
        record.dm_rows = 144;record.dm_columns = 144;
        record.dm_payload_length = 4096;
        for i in 0..4096 {record.dm_payload[i] = (i % 256) as i64;}
        assert_eq!(symbology_id(&record.symbology), 11);
        let info = own_dm_info(&record).unwrap();
        let counted = counted_dm_payload(&record);
        assert_eq!(info.payload_bytes.len(), 4096);
        assert_eq!(info.payload_bytes, counted);
        assert!(!info.has_text);
        record.dm_payload[0] = 99;
        record.dm_rows = 10;
        assert_eq!(info.payload_bytes[0], 0);
        assert_eq!(info.rows, 144);
        record.dm_rows = 144;
        record.dm_payload_length = 4097;
        assert!(catch_unwind(AssertUnwindSafe(|| dm_metadata(&record))).is_err());
        record.dm_payload_length = 0;record.dm_has_text = true;
        assert_eq!(own_dm_info(&record).unwrap().payload_bytes, Vec::<u8>::new());
        record.dm_has_text = false;record.text = "not available".into();
        assert!(catch_unwind(AssertUnwindSafe(|| dm_metadata(&record))).is_err());
        record.text.clear();record.dm_fnc1_position = 2;record.dm_application_indicator = 229;
        assert_eq!(dm_metadata(&record).application_indicator, 229);
        record.dm_application_indicator = 230;
        assert!(catch_unwind(AssertUnwindSafe(|| dm_metadata(&record))).is_err());
    }

    #[test]
    fn datamatrix_transcoded_text_count_is_independent_of_binary_count() {
        let mut record = PortableBarcode::new();
        record.symbology = "DATA_MATRIX".into();
        record.dm_rows = 10; record.dm_columns = 10;
        record.dm_has_text = true; record.dm_eci = 3;
        record.dm_payload_length = 3;
        record.dm_payload[0] = 0; record.dm_payload[1] = 233; record.dm_payload[2] = 0;
        record.text = "\0é\0".into();
        validate_text(&record.text, &record.symbology);
        let info = own_dm_info(&record).unwrap();
        let counted = counted_text(&record.text);
        let utf8: Vec<u8> = counted[..record.text.len()].iter().map(|byte| *byte as u8).collect();
        assert_eq!(record.text.len(), 4);
        assert_eq!(utf8, [0, 195, 169, 0]);
        assert!(counted[4..].iter().all(|byte| *byte == 0));
        assert_eq!(info.payload_bytes, [0, 233, 0]);
        assert!(info.has_text);
        record.text.clear(); record.dm_payload[1] = 0;
        assert_eq!(info.payload_bytes, [0, 233, 0]);
    }

    #[test]
    fn pdf417_transport_counts_every_metadata_field_and_zeros_native_scratch_tails() {
        use crate::pdf417::decoder::EciControl;
        let mut record = PortableBarcode::new();
        record.enable_pdf417();
        record.symbology = "PDF417".into();
        record.text = "\0é\0".into();
        let p = record.pdf417.as_deref_mut().unwrap();
        p.present = true;
        p.variant = Pdf417Variant::Compact;
        p.rows = 6; p.columns = 2;
        p.error_correction_level = Some(2);
        p.error_correction_codewords = 8; p.corrected_codewords = 2;
        p.has_text = true; p.eci = Some(3); p.reader_initialization = true;
        p.payload.fill(42); p.payload[..3].copy_from_slice(&[0, 233, 0]); p.payload_len = 3;
        p.eci_controls.fill(EciControl { offset: 99, control: 99, assignment: 99 });
        p.eci_controls[0] = EciControl { offset: 0, control: 927, assignment: 3 };
        p.eci_control_count = 1;
        p.macro_present = true; p.macro_segment_index = 99998; p.macro_last_segment = true;
        p.macro_file_id.fill(b'9'); p.macro_file_id[..6].copy_from_slice(b"000899"); p.macro_file_id_len = 6;
        p.macro_optional_fields.fill(999); p.macro_optional_fields[..2].copy_from_slice(&[0, 928]);
        p.macro_optional_count = 2;
        validate_text(&record.text, &record.symbology);
        validate_pdf417_metadata(&record);
        let owned = counted_pdf417_info(&record);
        assert_eq!((owned.has_text, owned.variant, owned.rows, owned.columns), (1, 2, 6, 2));
        assert_eq!((owned.error_correction_level, owned.error_correction_codewords,
            owned.corrected_codewords, owned.eci, owned.reader_initialization), (2, 8, 2, 3, 1));
        assert_eq!((record.text.len(), owned.payload_length), (4, 3));
        assert_eq!(&owned.payload[..3], &[0, 233, 0]);
        assert_eq!(owned.eci_control_count, 1);
        assert_eq!(owned.eci_controls[0], BarryPdf417ECI { offset: 0, control: 927, assignment: 3 });
        assert_eq!((owned.macro_segment_index, owned.macro_last_segment, owned.macro_file_id_length,
            owned.macro_optional_count), (99998, 1, 6, 2));
        assert!(owned.macro_file_id[..6].iter().map(|&c| c as u8).eq(b"000899".iter().copied()));
        assert_eq!(&owned.macro_optional_fields[..2], &[0, 928]);
        assert_pdf417_tails(&owned);

        record.text.clear();
        let p = record.pdf417.as_deref_mut().unwrap();
        p.has_text = false;
        p.payload_len = 4096;
        for (index, byte) in p.payload.iter_mut().enumerate() { *byte = index as u8; }
        p.eci_control_count = 928;
        for (index, control) in p.eci_controls.iter_mut().enumerate() {
            *control = EciControl { offset: index as u16, ..match index % 3 {
                0 => EciControl { offset: 0, control: 927, assignment: 3 },
                1 => EciControl { offset: 0, control: 926, assignment: 810899 },
                _ => EciControl { offset: 0, control: 925, assignment: 811799 },
            }};
        }
        p.macro_file_id_len = 2784;
        for group in p.macro_file_id.chunks_exact_mut(3) { group.copy_from_slice(b"899"); }
        p.macro_optional_count = 928;
        p.macro_optional_fields.fill(928);
        validate_pdf417_metadata(&record);
        let maximum = counted_pdf417_info(&record);
        assert_eq!(maximum.payload_length, 4096);
        assert_eq!(maximum.payload[255], 255);
        assert_eq!(maximum.payload[4095], 255);
        assert_eq!(maximum.eci_control_count, 928);
        assert_eq!(maximum.eci_controls[926], BarryPdf417ECI { offset: 926, control: 925, assignment: 811799 });
        assert_eq!(maximum.eci_controls[927], BarryPdf417ECI { offset: 927, control: 927, assignment: 3 });
        assert_eq!((maximum.macro_file_id_length, maximum.macro_optional_count), (2784, 928));
        assert_eq!(maximum.macro_file_id[2783] as u8, b'9');
        assert_eq!(maximum.macro_optional_fields[927], 928);
        assert_pdf417_tails(&maximum);

        record.clear_pdf417();
        record.symbology = "CODE_128".into();
        validate_pdf417_metadata(&record);
        assert_eq!(counted_pdf417_info(&record), BarryPdf417Info::ABSENT);
        assert_eq!(&owned.payload[..3], &[0, 233, 0]);
        assert_eq!(owned.macro_segment_index, 99998);
        assert_pdf417_tails(&owned);
    }

    #[test]
    fn defaults_version_and_option_boundaries() {
        assert_eq!(barry_abi_version(), 16);
        assert_eq!(barry_options_contract_version(), 6);
        assert_eq!(barry_supported_symbologies(), 0xfee70);
        assert_eq!(requested_symbologies(selection(0xfee70), SymbologySet::ALL),
            Ok(SymbologySelection::default()));
        assert_eq!(BARRY_EAN_UPC, 18);
        assert_eq!(BARRY_ITF, 19);
        assert_eq!(BARRY_HAN_XIN, 20);
        assert_eq!(requested_symbologies(selection(0x7ee70), SymbologySet::ALL).unwrap()
            .enabled.bits(), 0x7ee70);
        assert_eq!(requested_symbologies(selection(RETAIL_MASK), SymbologySet::default()),
            Err(BARRY_UNSUPPORTED_SYMBOLOGY));
        assert_eq!(requested_symbologies(selection(RETAIL_MASK | 1), SymbologySet::default()),
            Err(BARRY_INVALID_ARGUMENT));
        assert_eq!(ScanOptions::default(), ScanOptions {
            budget_ms: 0, max_regions: 32, symbologies: None });
        assert_eq!(LocalizationOptions::default(), LocalizationOptions {
            budget_ms: 0, max_regions: 32, symbologies: None });
        assert_eq!(ScanError::InvalidLocalizationOptions.to_string(), "invalid localization options");
        assert_eq!(ScanError::InvalidDecodingOptions.to_string(), "invalid decoding options");
        for (budget, cap) in [(0, 0), (0, 129), (5000, 0), (u64::MAX, 129)] {
            assert_eq!(validate_decoding_options(budget, cap), Err(ScanError::InvalidDecodingOptions));
            assert_eq!(validate_localization_options(LocalizationOptions { budget_ms: budget,
                max_regions: cap, symbologies: None }), Err(ScanError::InvalidLocalizationOptions));
        }
        for budget in [0, 1, 1000, 5000, u32::MAX as u64 + 1, u64::MAX] {
            for cap in [1, 32, 128] {
                assert_eq!(validate_decoding_options(budget, cap), Ok(()));
                assert_eq!(validate_localization_options(LocalizationOptions {
                    budget_ms: budget, max_regions: cap, symbologies: None }), Ok(()));
            }
        }
    }

    #[test]
    fn deadlines_reserve_only_explicit_budgets() {
        let started = 10.0;
        assert_eq!(localization_deadline(started, 0), f64::INFINITY);
        assert_eq!(decoding_deadline(started, 0), f64::INFINITY);
        assert_eq!(localization_deadline(started, 1), started);
        assert_eq!(decoding_deadline(started, 1), started);
        assert_eq!(localization_deadline(started, 100), started + 0.099);
        assert_eq!(decoding_deadline(started, 100), started + 0.097);
    }

    #[test]
    fn unlimited_completed_decode_keeps_real_elapsed_past_old_defaults() {
        let mut decoder = RegionDecoder::new();
        let decoded = decoder.decode_regions_gray(&[255; 100], 10, 10, 10, &[region()], DecodeOptions { budget_ms: 0, symbologies: None }).unwrap();
        assert!(decoded.barcodes.is_empty());
        assert!(decoded.complete);
        assert_eq!(decoded.stop_reason, LocalizationStop::Complete);
        assert_eq!(decoded.localization_ms, 0.0);
        assert!(decoded.elapsed_ms.is_finite() && decoded.elapsed_ms >= 0.0);

        // Inject an earlier original entry clock, rather than sleeping or
        // depending on machine speed to exceed the former 50/100-ms defaults.
        let started = perf_counter() - 0.2;
        let state = RunState { count: 0, stop_reason: LocalizationStop::Complete,
            localization_ms: 0.0 };
        let unlimited = finish_decoding(decoded.barcodes, state, started, 0, decoded.execution);
        assert!(unlimited.complete);
        assert_eq!(unlimited.stop_reason, LocalizationStop::Complete);
        assert!(unlimited.elapsed_ms.is_finite() && unlimited.elapsed_ms >= 200.0);
        let timed = finish_decoding(Vec::new(), state, started, 100, unlimited.execution);
        assert!(!timed.complete);
        assert_eq!(timed.stop_reason, LocalizationStop::Deadline);
        assert!(timed.elapsed_ms >= 200.0);
    }

    #[test]
    fn supplied_geometry_matches_canonical_finite_convex_policy() {
        let expected = region().corners;
        assert_eq!(canonical_corners(&[9.0, 9.0, 9.0, 0.0, 0.0, 0.0, 0.0, 9.0]).unwrap(), expected);
        assert_eq!(canonical_corners(&expected).unwrap(), expected);
        for corners in [
            [0.0; 8],
            [0.0, 0.0, 9.0, 9.0, 9.0, 0.0, 0.0, 9.0],
            [0.0, 0.0, 9.0, 0.0, f64::NAN, 9.0, 0.0, 9.0],
            [0.0, 0.0, 9.0, 0.0, 9.0, f64::INFINITY, 0.0, 9.0],
        ] {
            assert_eq!(canonical_corners(&corners), Err(ScanError::InvalidDecodingRegion));
        }
        let outside = [-10.0, -10.0, 20.0, -10.0, 20.0, 20.0, -10.0, 20.0];
        assert_eq!(canonical_corners(&outside).unwrap(), outside);
    }

    #[test]
    fn one_ms_validates_without_search_or_stale_output() {
        let mut scanner = Scanner::new();
        scanner.workspace.localizer.count = 1;
        scanner.workspace.decoder.count = 1;
        let pixels = [255; 27]; // final row has no padding
        let localized = scanner.find_regions_gray(&pixels, 5, 3, 11,
            LocalizationOptions { budget_ms: 1, max_regions: 2, symbologies: None }).unwrap();
        assert!(localized.regions.is_empty());
        assert_eq!(localized.stop_reason, LocalizationStop::Deadline);
        let decoded = scanner.scan_gray(&pixels, 5, 3, 11,
            ScanOptions { budget_ms: 1, max_regions: 2, symbologies: None }).unwrap();
        assert!(decoded.barcodes.is_empty());
        assert!(!decoded.complete);
        assert_eq!(decoded.stop_reason, LocalizationStop::Deadline);
        assert_eq!(decoded.localization_ms, 0.0);
        assert_eq!(scanner.workspace.localizer.count, 0);
        assert_eq!(scanner.workspace.decoder.count, 0);
        assert_eq!(scanner.scan_gray(&pixels[..26], 5, 3, 11, ScanOptions::default()),
            Err(ScanError::BufferTooSmall));
        assert_eq!(validate_image(27, 5, 3, 4), Err(ScanError::InvalidStride));
        assert_eq!(validate_image(27, 0, 3, 11), Err(ScanError::InvalidDimensions));
    }

    #[test]
    fn standalone_decoder_uses_corners_only_and_validates_at_one_ms() {
        let mut decoder = RegionDecoder::new();
        let result = decoder.decode_regions_gray(&[255; 100], 10, 10, 10, &[region()], DecodeOptions { budget_ms: 1, symbologies: None }).unwrap();
        assert!(result.barcodes.is_empty());
        assert_eq!(result.stop_reason, LocalizationStop::Deadline);
        assert_eq!(result.localization_ms, 0.0);
        let mut invalid = region();
        invalid.corners[0] = f64::NAN;
        assert_eq!(decoder.decode_regions_gray(&[255; 100], 10, 10, 10, &[invalid],
            DecodeOptions { budget_ms: 1, symbologies: None }),
            Err(ScanError::InvalidDecodingRegion));
        assert_eq!(decoder.decode_regions_gray(&[255; 100], 10, 10, 10,
            &vec![region(); 129], DecodeOptions { budget_ms: 1, symbologies: None }),
            Err(ScanError::TooManyDecodingRegions));
    }


    #[test]
    fn c_all_operations_preflight_capacity_without_search_or_records() {
        let mut handle = handle();
        handle.scanner.workspace.localizer.count = 17;
        handle.scanner.workspace.decoder.count = 19;
        let pixels = [255; 100];
        let mut outputs = Outputs::new();
        let scalars = outputs.scalars();
        let status = unsafe { c_decode(&mut handle, pixels.as_ptr(), pixels.len(), 10, 10, 10, CDecoding::Scan(ScanOptions { budget_ms: 0, max_regions: 2, symbologies: None }), outputs.records.as_mut_ptr(), 1, scalars, perf_counter(), selection(RETAIL_MASK), 0.0) };
        assert_eq!(status, BARRY_OUTPUT_TOO_SMALL);
        assert_eq!(outputs.count, 2);
        outputs.count = 0;
        outputs.assert_cleared();
        let supplied = [BarryRegion { left: 99, top: 99, right: 0, bottom: 0,
            corners: region().corners }; 2];
        let status = unsafe { c_decode(&mut handle, pixels.as_ptr(), pixels.len(), 10, 10, 10, CDecoding::Supplied { regions: supplied.as_ptr(), count: 2, budget_ms: 0 }, outputs.records.as_mut_ptr(), 1, scalars, perf_counter(), selection(RETAIL_MASK), 0.0) };
        assert_eq!(status, BARRY_OUTPUT_TOO_SMALL);
        assert_eq!(outputs.count, 2);
        outputs.count = 0;
        outputs.assert_cleared();
        let mut out_region = BarryRegion { left: 99, top: 99, right: 99, bottom: 99,
            corners: [99.0; 8] };
        let status = unsafe { barry_find_regions_gray(&mut handle, pixels.as_ptr(), pixels.len(), 10, 10, 10, 0, selection(RETAIL_MASK), 0.0, 2, &mut out_region, 1, &mut outputs.count, &mut outputs.complete, &mut outputs.stop, &mut outputs.elapsed, &mut outputs.execution) };
        assert_eq!(status, BARRY_OUTPUT_TOO_SMALL);
        assert_eq!(outputs.count, 2);
        assert_eq!(out_region.corners, [99.0; 8]);
        assert_eq!(handle.scanner.workspace.localizer.count, 17);
        assert_eq!(handle.scanner.workspace.decoder.count, 19);
    }

    #[test]
    fn c_zero_supplied_regions_returns_complete_empty_result_with_zero_localization() {
        let mut handle = handle();
        let pixels = [255; 9];
        let mut outputs = Outputs::new();
        let status = unsafe { barry_decode_regions_gray(&mut handle, pixels.as_ptr(), pixels.len(), 3, 3, 3, ptr::null(), 0, 1000, selection(RETAIL_MASK), 0.0, ptr::null_mut(), 0, &mut outputs.count, &mut outputs.complete, &mut outputs.stop, &mut outputs.elapsed, &mut outputs.localization, &mut outputs.execution) };
        assert_eq!(status, BARRY_OK);
        assert_eq!(outputs.count, 0);
        assert_eq!(outputs.complete, 1);
        assert_eq!(outputs.stop, BARRY_LOCALIZATION_COMPLETE);
        assert_eq!(outputs.localization, 0.0);
        outputs.records.iter().for_each(assert_sentinel);
    }

    #[test]
    fn c_unlimited_and_explicit_timeout_share_the_original_entry_clock() {
        let mut handle = handle();
        let pixels = [255; 9];
        for budget_ms in [0, 100] {
            let mut outputs = Outputs::new();
            let scalars = outputs.scalars();
            let status = unsafe { c_decode(&mut handle, pixels.as_ptr(), pixels.len(), 3, 3, 3, CDecoding::Supplied { regions: ptr::null(), count: 0, budget_ms }, outputs.records.as_mut_ptr(), 2, scalars, perf_counter() - 0.2, selection(RETAIL_MASK), 0.0) };
            assert_eq!(status, BARRY_OK);
            assert_eq!(outputs.count, 0);
            assert_eq!(outputs.complete, u8::from(budget_ms == 0));
            assert_eq!(outputs.stop, if budget_ms == 0 {
                BARRY_LOCALIZATION_COMPLETE
            } else {
                BARRY_LOCALIZATION_DEADLINE
            });
            assert!(outputs.elapsed.is_finite() && outputs.elapsed >= 200.0);
            assert_eq!(outputs.localization, 0.0);
            outputs.records.iter().for_each(assert_sentinel);
        }
    }

    #[test]
    fn c_large_finite_budgets_and_empty_sets_do_not_search_or_narrow() {
        let mut handle = handle();
        let pixels = [255; 100];
        let supplied = BarryRegion { left: 0, top: 0, right: 9, bottom: 9,
            corners: region().corners };
        for budget_ms in [1001, 5000, u32::MAX as u64 + 1, u64::MAX] {
            let mut outputs = Outputs::new();
            let status = unsafe { barry_scan_gray(&mut handle, pixels.as_ptr(), pixels.len(),
                10, 10, 10, budget_ms, selection(0), 0.0, 2, outputs.records.as_mut_ptr(), 2,
                &mut outputs.count, &mut outputs.complete, &mut outputs.stop,
                &mut outputs.elapsed, &mut outputs.localization, &mut outputs.execution) };
            assert_eq!(status, BARRY_OK);
            assert_eq!((outputs.count, outputs.complete, outputs.stop), (0, 1, 0));
            outputs.records.iter().for_each(assert_sentinel);
            assert_eq!(outputs.execution.participant_limit, 1);
            let status = unsafe { barry_decode_regions_gray(&mut handle, pixels.as_ptr(), pixels.len(),
                10, 10, 10, &supplied, 1, budget_ms, selection(0), 0.0,
                outputs.records.as_mut_ptr(), 2, &mut outputs.count, &mut outputs.complete,
                &mut outputs.stop, &mut outputs.elapsed, &mut outputs.localization,
                &mut outputs.execution) };
            assert_eq!(status, BARRY_OK);
            assert_eq!((outputs.count, outputs.complete, outputs.stop), (0, 1, 0));
            assert_eq!(outputs.localization, 0.0);
            let mut localized = supplied;
            let status = unsafe { barry_find_regions_gray(&mut handle, pixels.as_ptr(), pixels.len(),
                10, 10, 10, budget_ms, selection(0), 0.0, 1, &mut localized, 1,
                &mut outputs.count, &mut outputs.complete, &mut outputs.stop,
                &mut outputs.elapsed, &mut outputs.execution) };
            assert_eq!(status, BARRY_OK);
            assert_eq!((outputs.count, outputs.complete, outputs.stop), (0, 1, 0));
            assert_eq!(localized, supplied);
        }
    }

    #[test]
    fn c_invalid_ranges_and_missing_scalars_clear_only_independent_outputs() {
        let mut handle = handle();
        let pixels = [255; 9];
        for operation in [CDecoding::Scan(ScanOptions::default()),
            CDecoding::Supplied { regions: ptr::null(), count: 1, budget_ms: 50 }]
        {
            let mut outputs = Outputs::new();
            let mut scalars = outputs.scalars();
            scalars.stop = ptr::null_mut();
            let status = unsafe { c_decode(&mut handle, pixels.as_ptr(), pixels.len(), 3, 3, 3, operation, outputs.records.as_mut_ptr(), 2, scalars, perf_counter(), selection(RETAIL_MASK), 0.0) };
            assert_eq!(status, BARRY_INVALID_ARGUMENT);
            assert_eq!(outputs.stop, 99);
            outputs.stop = 0;
            outputs.assert_cleared();
        }
        let mut outputs = Outputs::new();
        let scalars = outputs.scalars();
        let status = unsafe { c_decode(&mut handle, pixels.as_ptr(), pixels.len(), 3, 3, 3, CDecoding::Scan(ScanOptions::default()), outputs.records.as_mut_ptr(), usize::MAX / size_of::<BarryBarcode>() + 1, scalars, perf_counter(), selection(RETAIL_MASK), 0.0) };
        assert_eq!(status, BARRY_INVALID_ARGUMENT);
        outputs.assert_cleared();
        let mut words = [usize::MAX; 9];
        let original = words;
        let mut scalars = outputs.scalars();
        scalars.count = words.as_mut_ptr();
        let status = unsafe { c_decode(&mut handle, words.as_ptr().cast(), size_of::<[usize; 9]>(), 3, 3, 3, CDecoding::Scan(ScanOptions::default()), outputs.records.as_mut_ptr(), 2, scalars, perf_counter(), selection(RETAIL_MASK), 0.0) };
        assert_eq!(status, BARRY_INVALID_ARGUMENT);
        assert_eq!(words, original);
        let mut outputs = Outputs::new();
        let scalars = outputs.scalars();
        let misaligned = outputs.records.as_mut_ptr().cast::<u8>().wrapping_add(1).cast();
        let status = unsafe { c_decode(&mut handle, pixels.as_ptr(), pixels.len(), 3, 3, 3, CDecoding::Scan(ScanOptions::default()), misaligned, 1, scalars, perf_counter(), selection(RETAIL_MASK), 0.0) };
        assert_eq!(status, BARRY_INVALID_ARGUMENT);
        outputs.assert_cleared();
    }

    #[test]
    fn c_supplied_input_cannot_overlap_output_or_scalars() {
        let mut handle = handle();
        let pixels = [255; 100];
        let mut supplied = BarryRegion { left: 0, top: 0, right: 9, bottom: 9,
            corners: region().corners };
        let original = supplied;
        let mut outputs = Outputs::new();
        let mut scalars = outputs.scalars();
        scalars.elapsed = supplied.corners.as_mut_ptr();
        let status = unsafe { c_decode(&mut handle, pixels.as_ptr(), pixels.len(), 10, 10, 10, CDecoding::Supplied { regions: &supplied, count: 1, budget_ms: 50 }, outputs.records.as_mut_ptr(), 2, scalars, perf_counter(), selection(RETAIL_MASK), 0.0) };
        assert_eq!(status, BARRY_INVALID_ARGUMENT);
        assert_eq!(supplied, original);
        assert_eq!(outputs.count, 0);
        assert_eq!(outputs.localization, 0.0);
        outputs.records.iter().for_each(assert_sentinel);
    }

    #[test]
    fn c_panic_poisons_handle_and_preserves_records() {
        let mut handle = handle();
        let failure = catch_unwind(AssertUnwindSafe(|| {
            handle.scanner.execution.with_call(|| panic!("controlled decoding-call unwind"));
        }));
        assert!(failure.is_err());
        let pixels = [255; 9];
        let mut outputs = Outputs::new();
        let status = unsafe { barry_decode_regions_gray(&mut handle, pixels.as_ptr(), pixels.len(), 3, 3, 3, ptr::null(), 0, 1000, selection(RETAIL_MASK), 0.0, outputs.records.as_mut_ptr(), 2, &mut outputs.count, &mut outputs.complete, &mut outputs.stop, &mut outputs.elapsed, &mut outputs.localization, &mut outputs.execution) };
        assert_eq!(status, BARRY_INTERNAL_ERROR);
        assert!(!handle.valid);
        outputs.assert_cleared();
        let status = unsafe { barry_scan_gray(&mut handle, pixels.as_ptr(), pixels.len(), 3, 3, 3, 1, selection(RETAIL_MASK), 0.0, 2, outputs.records.as_mut_ptr(), 2, &mut outputs.count, &mut outputs.complete, &mut outputs.stop, &mut outputs.elapsed, &mut outputs.localization, &mut outputs.execution) };
        assert_eq!(status, BARRY_INTERNAL_ERROR);
        outputs.assert_cleared();
    }

    struct TestAbiOwner(*mut BarryScanner);
    impl TestAbiOwner {
        fn new() -> Self {
            let pointer = barry_scanner_new(0);
            assert!(!pointer.is_null(), "actual ABI14 owner construction");
            Self(pointer)
        }
    }
    impl Drop for TestAbiOwner {
        fn drop(&mut self) { unsafe { barry_scanner_free(self.0) }; }
    }
    fn abi_pixels(owner: &TestAbiOwner, image: &crate::pdf417::test_images::Raster,
        region: Option<&Region>, requested: BarrySymbologySelection) -> Outputs
    {
        let mut outputs = Outputs::new();
        let status = unsafe {
            if let Some(region) = region {
                // This exported supplied path calls decode_until directly, not
                // RegionDecoder's public Rust entry or a serializer-side filter.
                let supplied = BarryRegion { left: region.left, top: region.top,
                    right: region.right, bottom: region.bottom, corners: region.corners };
                barry_decode_regions_gray(owner.0, image.pixels.as_ptr(), image.pixels.len(), image.width, image.height, image.stride, &supplied, 1, 0, requested, 0.0, outputs.records.as_mut_ptr(), 2, &mut outputs.count, &mut outputs.complete, &mut outputs.stop, &mut outputs.elapsed, &mut outputs.localization, &mut outputs.execution)
            } else {
                barry_scan_gray(owner.0, image.pixels.as_ptr(), image.pixels.len(), image.width, image.height, image.stride, 0, requested, 0.0, 2, outputs.records.as_mut_ptr(), 2, &mut outputs.count, &mut outputs.complete, &mut outputs.stop, &mut outputs.elapsed, &mut outputs.localization, &mut outputs.execution)
            }
        };
        assert_eq!(status, BARRY_OK, "ABI14 owner must remain healthy for every supported subset");
        assert_ne!(outputs.stop, BARRY_LOCALIZATION_DEADLINE);
        if region.is_some() { assert_eq!(outputs.localization, 0.); }
        outputs
    }
    fn abi_regions(owner: &TestAbiOwner, image: &crate::pdf417::test_images::Raster,
        requested: BarrySymbologySelection) -> Vec<BarryRegion>
    {
        let empty = BarryRegion { left: 0, top: 0, right: 0, bottom: 0, corners: [0.; 8] };
        let mut regions = vec![empty; 32];
        let (mut count, mut complete, mut stop, mut elapsed) = (0, 0, 0, 0.);
        let mut execution = BarryExecutionInfo::default();
        let status = unsafe { barry_find_regions_gray(owner.0, image.pixels.as_ptr(),
            image.pixels.len(), image.width, image.height, image.stride, 0, requested, 0.0, 32,
            regions.as_mut_ptr(), regions.len(), &mut count, &mut complete, &mut stop,
            &mut elapsed, &mut execution) };
        assert_eq!(status, BARRY_OK);
        assert_ne!(stop, BARRY_LOCALIZATION_DEADLINE);
        regions.truncate(count);
        regions
    }

    fn assert_pdf417_tails(info: &BarryPdf417Info) {
        assert!(info.payload[info.payload_length as usize..].iter().all(|&v| v == 0));
        assert!(info.eci_controls[info.eci_control_count as usize..].iter()
            .all(|v| *v == BarryPdf417ECI::default()));
        assert!(info.macro_file_id[info.macro_file_id_length as usize..].iter().all(|&v| v == 0));
        assert!(info.macro_optional_fields[info.macro_optional_count as usize..].iter().all(|&v| v == 0));
    }

    #[test]
    fn abi_pdf417_full_compact_micro_scan_supplied_masks_bytes_and_owned_reuse() {
        use crate::pdf417::test_images;
        let owner = TestAbiOwner::new();
        let mut retained = Vec::new();
        for index in 0..test_images::VECTORS.len() {
            let fixture = &test_images::VECTORS[index];
            let (image, region) = test_images::pdf(index);
            let original_pixels = image.pixels.clone();
            let kind = 12;
            let selected = 1 << (kind - 1);
            let subtype = if fixture.variant == Pdf417Variant::Micro { 2 } else { 1 };
            for supplied in [None, Some(&region)] {
                for mask in [0x7ee70, 0x1ee70, selected] {
                    let requested = BarrySymbologySelection { pdf417_subtypes: subtype, ..selection(mask) };
                    let result = abi_pixels(&owner, &image, supplied, requested);
                    assert_eq!(result.count, 1, "writer fixture {index}, supplied={}, mask={mask}", supplied.is_some());
                    let b = &result.records[0];
                    assert_eq!(b.symbology, kind);
                    let p = unsafe { &b.format_info.pdf417_info };
                    assert_eq!((b.votes, b.scanlines), (1, 0));
                    assert_eq!(b.qr_info, BarryQRInfo::ABSENT);
                    assert_eq!(b.dm_info, BarryDataMatrixInfo::ABSENT);
                    assert_eq!(b.dm_payload_length, 0);
                    assert_eq!(b.dm_payload, [0; 4096]);
                    assert_eq!(p.payload_length as usize, fixture.payload.len());
                    assert_eq!(&p.payload[..p.payload_length as usize], fixture.payload);
                    assert_eq!(p.variant, match fixture.variant {
                        Pdf417Variant::Full => 1, Pdf417Variant::Compact => 2, Pdf417Variant::Micro => 3,
                    });
                    assert_eq!((p.rows, p.columns), (i32::from(fixture.rows), i32::from(fixture.columns)));
                    assert_eq!(p.error_correction_level, fixture.ecc.map_or(-1, i32::from));
                    assert_eq!(p.error_correction_codewords, i32::from(fixture.check_words));
                    assert_eq!(p.corrected_codewords, 0);
                    assert_eq!(p.eci, fixture.eci.map_or(-1, |v| v as i32));
                    let has_text = fixture.payload.is_ascii() || fixture.eci == Some(26);
                    assert_eq!(p.has_text, i32::from(has_text));
                    if has_text {
                        assert_eq!(b.text_length as usize, fixture.payload.len());
                        assert!(b.text[..b.text_length as usize].iter()
                            .map(|&c| c as u8).eq(fixture.payload.iter().copied()));
                    } else {
                        assert_eq!(b.text_length, 0);
                    }
                    assert!(b.text[b.text_length as usize..].iter().all(|&v| v == 0));
                    assert_eq!(p.eci_control_count, u32::from(fixture.eci.is_some()));
                    if let Some(assignment) = fixture.eci {
                        assert_eq!(p.eci_controls[0], BarryPdf417ECI { offset: 0, control: 927, assignment });
                    }
                    assert_eq!(p.reader_initialization, 0);
                    assert_eq!(p.macro_segment_index, -1);
                    assert_eq!((p.macro_last_segment, p.macro_file_id_length, p.macro_optional_count), (0, 0, 0));
                    assert_pdf417_tails(p);
                    assert!(test_images::body_iou(&b.corners, &region) >= 0.80);
                    assert_sentinel(&result.records[1]);
                    retained.push(*b);
                }
                for requested in [selection(0), selection(0x670),
                    BarrySymbologySelection { pdf417_subtypes: 3 ^ subtype, ..selection(selected) },
                    BarrySymbologySelection { pdf417_subtypes: 0, ..selection(selected) }]
                {
                    let result = abi_pixels(&owner, &image, supplied, requested);
                    assert_eq!(result.count, 0, "unrequested stacked format {index}, selection={requested:?}");
                    result.records.iter().for_each(assert_sentinel);
                }
            }
            let requested = BarrySymbologySelection { pdf417_subtypes: subtype, ..selection(selected) };
            let localized = abi_regions(&owner, &image, requested);
            let candidate = localized.iter().find(|r| test_images::body_iou(&r.corners, &region) >= 0.80)
                .expect("PDF source localization retains symbol geometry");
            let supplied = Region { left: candidate.left, top: candidate.top,
                right: candidate.right, bottom: candidate.bottom, corners: candidate.corners };
            assert_eq!(abi_pixels(&owner, &image, Some(&supplied), requested).count, 1);
            assert!(abi_regions(&owner, &image,
                BarrySymbologySelection { pdf417_subtypes: 0, ..requested }).is_empty());
            assert!(abi_regions(&owner, &image, selection(0)).is_empty());
            assert_eq!(image.pixels, original_pixels);
        }
        let (image, region) = test_images::ean8();
        for mask in [0x7ee70, RETAIL_MASK] {
            for supplied in [None, Some(&region)] {
                let result = abi_pixels(&owner, &image, supplied, selection(mask));
                assert_eq!(result.count, 1);
                let b = &result.records[0];
                assert_eq!((b.symbology, b.text_length), (BARRY_EAN_UPC, 8));
                assert!(b.text[..8].iter().map(|&c| c as u8).eq(b"96385074".iter().copied()));
                let info = unsafe { barry_barcode_ean_upc(b).as_ref() }.unwrap();
                assert_eq!(*info, BarryEanUpcInfo { subtype: 2, supplement_length: 0 });
            }
        }
        assert!(abi_regions(&owner, &image, selection(RETAIL_MASK)).iter().any(|r|
            test_images::body_iou(&r.corners, &region) >= 0.80));
        drop(owner);
        for b in retained {
            assert!(matches!(b.symbology, 12 | 13));
            let p = unsafe { &b.format_info.pdf417_info };
            assert_pdf417_tails(p);
            assert!(!p.payload[..p.payload_length as usize].is_empty());
        }
    }

    #[test]
    fn c_retail_subtypes_and_required_policy_gate_decoding_but_not_localization() {
        let (image, region) = crate::pdf417::test_images::ean8();
        let owner = TestAbiOwner::new();
        let ean8 = BarrySymbologySelection { ean_upc_subtypes: 2, ..selection(RETAIL_MASK) };
        for policy in 0..=4 {
            let requested = BarrySymbologySelection { supplement_policy: policy, ..ean8 };
            for supplied in [None, Some(&region)] {
                let result = abi_pixels(&owner, &image, supplied, requested);
                if policy <= 1 {
                    assert_eq!(result.count, 1);
                    let record = &result.records[0];
                    assert_eq!(unsafe { barry_barcode_ean_upc(record).as_ref() },
                        Some(&BarryEanUpcInfo { subtype: 2, supplement_length: 0 }));
                } else {
                    assert_eq!(result.count, 0, "a required policy cannot accept a bare primary");
                    result.records.iter().for_each(assert_sentinel);
                }
            }
        }
        let required = BarrySymbologySelection { supplement_policy: 2, ..ean8 };
        assert!(abi_regions(&owner, &image, required).iter().any(|r|
            crate::pdf417::test_images::body_iou(&r.corners, &region) >= 0.80));
        for requested in [
            BarrySymbologySelection { enabled: 0, ..ean8 },
            BarrySymbologySelection { ean_upc_subtypes: 0, ..ean8 },
            BarrySymbologySelection { ean_upc_subtypes: 1, ..ean8 },
        ] {
            for supplied in [None, Some(&region)] {
                let result = abi_pixels(&owner, &image, supplied, requested);
                assert_eq!(result.count, 0);
                result.records.iter().for_each(assert_sentinel);
            }
        }
    }

    #[test]
    fn c_retail_attachment_preserves_combined_counted_text_and_zero_prefixed_suffix() {
        let (mut image, primary) = crate::pdf417::test_images::ean8();
        // EAN-2 "05": start, L(0), separator, G(5), each at the primary's 3 px pitch.
        let start = primary.right as usize + 9 * 3;
        for (module, bit) in b"10110001101010111001".iter().enumerate() {
            if *bit == b'1' {
                image.fill(start + 3 * module, primary.top as usize + 12,
                    start + 3 * (module + 1), primary.bottom as usize - 10, 0);
            }
        }
        let owner = TestAbiOwner::new();
        let mut owned = None;
        for (policy, expected) in [
            (0, Some("96385074")), (1, Some("9638507405")), (2, Some("9638507405")),
            (3, None), (4, Some("9638507405")),
        ] {
            let requested = BarrySymbologySelection { ean_upc_subtypes: 2, supplement_policy: policy,
                ..selection(RETAIL_MASK) };
            for supplied in [None, Some(&primary)] {
                let result = abi_pixels(&owner, &image, supplied, requested);
                assert_eq!(result.count, expected.is_some() as usize);
                if let Some(digits) = expected {
                    let result = &result.records[0];
                    assert_eq!(result.text, counted_text(digits));
                    assert_eq!(result.text_length as usize, digits.len());
                    let info = unsafe { barry_barcode_ean_upc(result).as_ref() }.unwrap();
                    assert_eq!(*info, BarryEanUpcInfo { subtype: 2,
                        supplement_length: (digits.len() - 8) as u8 });
                    if info.supplement_length == 2 { owned = Some(*result); }
                }
            }
        }
        drop(owner);
        let record = owned.unwrap();
        let info = unsafe { barry_barcode_ean_upc(&record).as_ref() }.unwrap();
        assert_eq!(info.supplement_length, 2);
        assert_eq!(record.text[8..10], [b'0' as c_char, b'5' as c_char]);
    }

    #[test]
    fn c_selections_reject_entire_request_without_mutation_and_owner_is_reusable() {
        let mut handle = handle();
        handle.scanner.workspace.localizer.count = 17;
        handle.scanner.workspace.decoder.count = 19;
        for operation in 0..3 {
            for bad in [
                selection(1 << 31), selection(0x100000), selection(1 << 12), selection(0xf), selection(0x1ffff),
                selection(0x3fff0), selection(1 << 7), selection(1 << 8),
                BarrySymbologySelection { ean_upc_subtypes: 0x10, ..selection(0) },
                BarrySymbologySelection { ean_upc_subtypes: u32::MAX, ..selection(RETAIL_MASK) },
                BarrySymbologySelection { supplement_policy: 5, ..selection(0) },
                BarrySymbologySelection { supplement_policy: u32::MAX, ..selection(RETAIL_MASK) },
                BarrySymbologySelection { itf_subtypes: 8, ..selection(0) },
                BarrySymbologySelection { itf_subtypes: u32::MAX, ..selection(ITF_MASK) },
                BarrySymbologySelection { itf_min_length: -1, ..selection(0) },
                BarrySymbologySelection { itf_max_length: -2, ..selection(0) },
                BarrySymbologySelection { itf_min_length: 5, itf_max_length: 4, ..selection(ITF_MASK) },
                BarrySymbologySelection { qr_subtypes: 8, ..selection(0) },
                BarrySymbologySelection { pdf417_subtypes: 4, ..selection(0) },
                BarrySymbologySelection { databar_subtypes: 128, ..selection(0) },
                BarrySymbologySelection { databar_read_linked_component: 2, ..selection(0) },
                BarrySymbologySelection { databar_read_linked_component: u32::MAX, ..selection(0) },
            ] {
                let mut outputs = Outputs::new();
                assert_eq!(unsafe { outputs.call(&mut handle, operation, 5000, bad, 0.0) },
                    BARRY_INVALID_ARGUMENT);
                outputs.assert_cleared();
                assert!(handle.valid);
                assert_eq!(handle.scanner.workspace.localizer.count, 17);
                assert_eq!(handle.scanner.workspace.decoder.count, 19);
            }
        }
        let (image, region) = crate::pdf417::test_images::ean8();
        let owner = TestAbiOwner(Box::into_raw(Box::new(handle)));
        for supplied in [None, Some(&region)] {
            let outputs = abi_pixels(&owner, &image, supplied, selection(RETAIL_MASK));
            assert_eq!(outputs.count, 1);
            assert_eq!(outputs.records[0].symbology, BARRY_EAN_UPC);
            assert!(outputs.execution.participants_used <= outputs.execution.participant_limit);
            assert!(outputs.execution.peak_participants <= outputs.execution.participants_used);
        }
    }

    #[test]
    fn c_clock_validation_and_expired_empty_calls_keep_the_original_entry() {
        let mut handle = handle();
        let now = barry_clock_now();
        assert!(now.is_finite() && now > 0.0);
        assert!(barry_clock_now() >= now);
        // Correlated entries must exist in this process's clock domain. Capture
        // a real entry before delay rather than subtracting past the lazy origin.
        let past_entry = barry_clock_now();
        std::thread::sleep(std::time::Duration::from_millis(201));
        for operation in 0..3 {
            for entry in [-1.0, f64::NAN, f64::INFINITY, f64::NEG_INFINITY, now + 60.0] {
                let mut outputs = Outputs::new();
                assert_eq!(unsafe { outputs.call(&mut handle, operation, 5000, selection(RETAIL_MASK), entry) },
                    BARRY_INVALID_ARGUMENT);
                outputs.assert_cleared();
                assert!(handle.valid);
            }
            let mut outputs = Outputs::new();
            assert_eq!(unsafe { outputs.call(&mut handle, operation, 100, selection(0), past_entry) }, BARRY_OK);
            assert_eq!((outputs.count, outputs.complete, outputs.stop),
                (0, 0, BARRY_LOCALIZATION_DEADLINE));
            assert!(outputs.elapsed >= 200.0);
            outputs.records.iter().for_each(assert_sentinel);
            assert!(outputs.execution.participants_used <= 1);
            assert!(outputs.execution.peak_participants <= 1);
            assert_eq!(unsafe { outputs.call(&mut handle, operation, 0, selection(0), 0.0) }, BARRY_OK);
            assert_eq!((outputs.count, outputs.complete, outputs.stop), (0, 1, 0));
        }
    }

    #[test]
    fn c_empty_set_still_validates_image_geometry_and_capacity() {
        let mut handle = handle();
        let pixels = [255; 100];
        let mut outputs = Outputs::new();
        let mut invalid = BarryRegion { left: 0, top: 0, right: 9, bottom: 9,
            corners: [0.0; 8] };
        assert_eq!(unsafe { barry_decode_regions_gray(&mut handle, pixels.as_ptr(), pixels.len(),
            10, 10, 10, &invalid, 1, 5000, selection(0), 0.0, outputs.records.as_mut_ptr(), 2,
            &mut outputs.count, &mut outputs.complete, &mut outputs.stop, &mut outputs.elapsed,
            &mut outputs.localization, &mut outputs.execution) }, BARRY_INVALID_ARGUMENT);
        outputs.assert_cleared();
        invalid.corners = region().corners;
        assert_eq!(unsafe { barry_decode_regions_gray(&mut handle, pixels.as_ptr(), pixels.len(),
            10, 10, 10, &invalid, 1, 5000, selection(0), 0.0, ptr::null_mut(), 0,
            &mut outputs.count, &mut outputs.complete, &mut outputs.stop, &mut outputs.elapsed,
            &mut outputs.localization, &mut outputs.execution) }, BARRY_OUTPUT_TOO_SMALL);
        assert_eq!(outputs.count, 1);
        assert_eq!(outputs.execution, BarryExecutionInfo::default());
        assert_eq!(unsafe { barry_scan_gray(&mut handle, pixels.as_ptr(), 99,
            10, 10, 10, 5000, selection(0), 0.0, 2, outputs.records.as_mut_ptr(), 2,
            &mut outputs.count, &mut outputs.complete, &mut outputs.stop, &mut outputs.elapsed,
            &mut outputs.localization, &mut outputs.execution) }, BARRY_INVALID_ARGUMENT);
        outputs.assert_cleared();
    }

    #[test]
    fn c_execution_output_is_required_independent_and_disjoint_from_every_range() {
        let mut handle = handle();
        let mut pixels = [255u8; 100];
        let mut supplied = BarryRegion { left: 0, top: 0, right: 9, bottom: 9,
            corners: region().corners };
        let original_supplied = supplied;
        for kind in 0..8 {
            let mut outputs = Outputs::new();
            let mut scalars = outputs.scalars();
            let mut overlap = [usize::MAX; 4];
            let mut misaligned_storage = [u32::MAX; 6];
            scalars.execution = match kind {
                0 => ptr::null_mut(),
                1 => misaligned_storage.as_mut_ptr().cast::<u8>().wrapping_add(1).cast(),
                2 => pixels.as_mut_ptr().cast(),
                3 => (&mut supplied as *mut BarryRegion).cast(),
                4 => outputs.records.as_mut_ptr().cast(),
                5 => {
                    scalars.count = overlap.as_mut_ptr();
                    overlap.as_mut_ptr().cast()
                }
                6 => (&mut handle as *mut BarryScanner).cast(),
                7 => (usize::MAX - 3) as *mut BarryExecutionInfo,
                _ => unreachable!(),
            };
            let status = unsafe { c_decode(&mut handle, pixels.as_ptr(), pixels.len(), 10, 10, 10,
                CDecoding::Supplied { regions: &supplied, count: 1, budget_ms: 5000 },
                outputs.records.as_mut_ptr(), 2, scalars, perf_counter(), selection(RETAIL_MASK), 0.0) };
            assert_eq!(status, BARRY_INVALID_ARGUMENT);
            assert_eq!(pixels, [255; 100]);
            assert_eq!(supplied, original_supplied);
            assert_eq!(overlap, [usize::MAX; 4]);
            assert_eq!(misaligned_storage, [u32::MAX; 6]);
            assert!(handle.valid);
            outputs.records.iter().for_each(assert_sentinel);
            assert_eq!((outputs.count, outputs.complete, outputs.stop),
                (if kind == 5 { 99 } else { 0 }, 0, 0));
            assert_eq!((outputs.elapsed, outputs.localization), (0.0, 0.0));
            // The invalid/overlapping execution destination is never touched.
            assert_eq!(outputs.execution.available_cpus, 99);
        }
    }

    #[test]
    fn c_execution_query_reports_allocation_without_search_and_validates_storage() {
        let owner = TestAbiOwner(barry_scanner_new(1));
        assert!(!owner.0.is_null());
        let mut info = BarryExecutionInfo::default();
        assert_eq!(unsafe { barry_scanner_execution_info(owner.0, &mut info) }, BARRY_OK);
        assert!(info.available_cpus >= 1);
        assert_eq!(info.participant_limit, 1);
        assert!(info.participants_used <= 1 && info.peak_participants <= 1);
        assert_eq!(unsafe { barry_scanner_execution_info(ptr::null(), &mut info) },
            BARRY_INVALID_ARGUMENT);
        assert_eq!(info, BarryExecutionInfo::default());
        assert_eq!(unsafe { barry_scanner_execution_info(owner.0, owner.0.cast()) },
            BARRY_INVALID_ARGUMENT);
        assert_eq!(unsafe { barry_scanner_execution_info(owner.0, ptr::null_mut()) },
            BARRY_INVALID_ARGUMENT);
        assert_eq!(unsafe { barry_scanner_execution_info(owner.0, &mut info) }, BARRY_OK);
        assert_eq!(info.participant_limit, 1);
        assert!(barry_scanner_new(u32::MAX).is_null());
    }

    #[test]
    fn c_large_budget_real_decode_then_empty_and_expired_calls_reset_usage_and_results() {
        let owner = TestAbiOwner(barry_scanner_new(1));
        assert!(!owner.0.is_null());
        let (image, region) = crate::pdf417::test_images::ean8();
        let supplied = BarryRegion { left: region.left, top: region.top,
            right: region.right, bottom: region.bottom, corners: region.corners };
        let mut outputs = Outputs::new();
        assert_eq!(unsafe { barry_decode_regions_gray(owner.0, image.pixels.as_ptr(), image.pixels.len(),
            image.width, image.height, image.stride, &supplied, 1, 5000, selection(RETAIL_MASK), 0.0,
            outputs.records.as_mut_ptr(), 2, &mut outputs.count, &mut outputs.complete,
            &mut outputs.stop, &mut outputs.elapsed, &mut outputs.localization,
            &mut outputs.execution) }, BARRY_OK);
        assert_eq!(outputs.count, 1);
        assert_eq!(outputs.records[0].symbology, BARRY_EAN_UPC);
        assert_eq!(outputs.execution.participants_used, 1);
        let owned = outputs.records[0];
        for operation in 0..3 {
            assert_eq!(unsafe { outputs.call(owner.0, operation, 5000, selection(0), 0.0) }, BARRY_OK);
            assert_eq!((outputs.count, outputs.complete, outputs.stop), (0, 1, 0));
            assert!(outputs.execution.participants_used <= 1);
            assert!(outputs.execution.peak_participants <= 1);
            assert_record_eq(&outputs.records[0], &owned);
            assert_eq!(unsafe { outputs.call(owner.0, operation, 1, selection(RETAIL_MASK), 0.0) }, BARRY_OK);
            assert_eq!((outputs.count, outputs.complete, outputs.stop),
                (0, 0, BARRY_LOCALIZATION_DEADLINE));
            assert_record_eq(&outputs.records[0], &owned);
        }
        let again = abi_pixels(&owner, &image, Some(&region), selection(RETAIL_MASK));
        assert_eq!(again.count, 1);
        assert_eq!(again.records[0].text, owned.text);
        drop(owner);
        assert_record_eq(&outputs.records[0], &owned);
    }
}

impl From<QRMetadata> for BarryQRInfo {
    fn from(value: QRMetadata) -> Self {
        Self {
            version: value.version, level: value.level, mask: value.mask,
            corrected_codewords: value.corrected_codewords, fnc1: value.fnc1,
            application_indicator: value.application_indicator, sequence_index: value.sequence_index,
            sequence_count: value.sequence_count, sequence_parity: value.sequence_parity,
            subtype: value.subtype,
        }
    }
}

impl From<DataMatrixMetadata> for BarryDataMatrixInfo {
    fn from(value: DataMatrixMetadata) -> Self {
        Self { has_text: value.has_text, rows: value.rows, columns: value.columns, eci: value.eci, gs1: value.gs1, corrected_codewords: value.corrected_codewords, macro_kind: value.macro_kind, sequence_index: value.sequence_index, sequence_count: value.sequence_count, sequence_file_id: value.sequence_file_id, reader_programming: value.reader_programming, fnc1_position: value.fnc1_position, application_indicator: value.application_indicator }
    }
}
