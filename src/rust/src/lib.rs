// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Independent barcode results with caller-controlled search and execution.
//!
//! A native application can depend on `barry` by path with `default-features = false`.
//! Open a scanner once on its owning thread, then borrow one byte per grayscale
//! pixel until the call returns. Results are independent of the input and scanner.
//!
//! ```
//! use barry::{LocalizationStop, ScanOptions, Scanner};
//!
//! # fn main() -> Result<(), Box<dyn std::error::Error>> {
//! let mut scanner = Scanner::try_new()?;
//! let white = [255u8];
//! let options = ScanOptions { budget_ms: 1, ..ScanOptions::default() };
//! match scanner.scan_gray(&white, 1, 1, 1, options) {
//!     Err(error) => return Err(error.into()), // invalid request; scanner remains usable
//!     Ok(result) => {
//!         for barcode in &result.barcodes {
//!             println!("{}: {:?}", barcode.symbology, barcode.text_view());
//!         }
//!         if result.stop_reason != LocalizationStop::Complete {
//!             eprintln!("Search incomplete: {:?}", result.stop_reason);
//!         }
//!         // The 1 ms budget reserves no time for inference. Empty is inconclusive.
//!         assert!(result.barcodes.is_empty() && !result.complete);
//!         assert_eq!(result.stop_reason, LocalizationStop::Deadline);
//!     }
//! }
//! # Ok(()) }
//! ```
//!
//! See the source tree's [file example](../../../examples/rust/README.md) for
//! image normalization. [`GrayFrame`] also borrows strided images and crop windows;
//! only `(height - 1) * stride + width` bytes must be accessible. Separate
//! [`Scanner::find_regions_frame`] (geometry only) and [`RegionDecoder::decode_regions_frame`]
//! (supplied geometry, no localization) calls on the same frame have **two** independent budgets.
//! Zero means unlimited; a positive budget includes validation, execution, reader
//! draining and result copying. A finite deadline is not hard real-time preemption.
//!
//! Use [`OPTIONS_CONTRACT_VERSION`] and [`Scanner::supported_symbologies`] for the
//! actual request contract and family catalog. Omitting the selection searches all
//! supported families; an explicit empty set searches none but still validates inputs.
//! Native handles are sequential and thread-confined. Calls share one recognition
//! thread that takes the parked caller's place in the participant cap. Auto permits
//! one additional image-processing helper when at least two CPUs are available.

mod algorithm;
mod buffers;
mod numeric;
mod linear;
mod proposal;
mod qr;
mod datamatrix;
mod pdf417;
mod aztec;
mod binary_rs;
mod maxicode;
mod databar;
mod dotcode;
mod hanxin;
mod prime_rs;
pub use databar::metadata::{DataBarInfo, DataBarLayout, DataBarLinkage, DataBarPacket};
mod pipeline;
mod image;
#[cfg(test)]
mod geometry;
mod projective;
mod execution;
mod assets;
mod clock;
mod options;
mod frame;
pub use frame::{GrayFrame, Quad};
#[cfg(not(target_arch = "wasm32"))]
mod init_error;
#[cfg(not(target_arch = "wasm32"))]
pub use init_error::InitError;
mod result_views;
pub use options::{
    DecodeOptions, ExecutionInfo, ExecutionOptions, LocalizationOptions, ScanOptions,
    EanUpcOptions, EanUpcSubtype, EanUpcSubtypeSet, SupplementPolicy,
    ItfOptions, ItfSubtype, ItfSubtypeSet,
    DataBarSubtype, DataBarSubtypeSet, Pdf417Subtype, Pdf417SubtypeSet, QrSubtype, QrSubtypeSet,
    Symbology, SymbologySelection, SymbologySet, OPTIONS_CONTRACT_VERSION,
};

#[cfg(all(feature = "c-abi", not(target_arch = "wasm32")))]
mod ffi;
#[cfg(all(feature = "c-abi", not(target_arch = "wasm32")))]
pub use ffi::*;

#[cfg(all(feature = "jni", not(target_arch = "wasm32")))]
mod jni;

use crate::algorithm::{
    region_decode, workspace_find_regions, workspace_scan, BarryRegionInputs,
    ProposalRegion, PortableBarcode, PortableWorkspace, RegionDecoderKernel, RecordPool,
};
use crate::execution::{ExecutionOwner, FrameMode, MatrixImage};
use crate::clock::perf_counter;
use std::error::Error;
use std::fmt;



/// Seconds in the platform clock domain. Transports capture this before any
/// validation, pixel upload or region conversion, then pass it unchanged to
/// `*_at`. JNI correlates Java elapsed durations into this native clock domain.
/// This is monotonic deadline time, not Unix time. On Wasm, initialize the
/// common browser clock first; otherwise this function panics.
#[doc(hidden)]
#[cfg(any(feature = "jni", target_arch = "wasm32"))]
pub fn transport_now() -> f64 {
    perf_counter()
}

/// Publish the owning browser realm's `performance.timeOrigin`, in milliseconds,
/// before constructors or helper readiness. Supply this same immutable value to
/// every helper; repeated initialization accepts only the identical value.
/// The value must be finite and nonnegative; a different value, including a
/// different floating-point bit representation, returns an error without
/// changing the installed origin.
#[doc(hidden)]
#[cfg(target_arch = "wasm32")]
pub fn initialize_browser_clock(common_origin_ms: f64) -> Result<(), &'static str> {
    clock::initialize_browser_clock(common_origin_ms)
}

/// The common origin used by `transport_now`. JS entry clocks must use
/// `(performance.timeOrigin + performance.now() - this_origin) / 1000`.
/// Panics before initialize_browser_clock succeeds; never substitute a worker's
/// independent timeOrigin after the common origin has been published.
#[doc(hidden)]
#[cfg(target_arch = "wasm32")]
pub fn browser_clock_origin_ms() -> f64 {
    clock::browser_clock_origin_ms()
}

/// Initialize caller-inclusive threaded capacity in an isolated dedicated Worker
/// before constructing owners. participants is 1..=observed available browser
/// CPUs and starts participants-1 persistent helpers; zero is not Auto here.
/// common_origin_ms follows initialize_browser_clock's immutable millisecond
/// contract. Readiness includes helper clock initialization. Repeated ready
/// initialization accepts the same capacity/origin; incompatible capacity,
/// missing isolation/CPU availability, concurrent initialization or closed state
/// returns a JS error. A startup failure is terminal: terminate the complete
/// Worker/helper subtree rather than downgrade or reuse its module/memory.
#[doc(hidden)]
#[cfg(all(target_arch = "wasm32", feature = "wasm-threads"))]
pub async fn initialize_thread_pool(common_origin_ms: f64, participants: usize) -> Result<(), wasm_bindgen::JsValue> {
    execution::initialize_thread_pool(common_origin_ms, participants).await
}

/// Close the dispatch gate after all owners close; the transport then terminates
/// the dedicated Worker stack because the global Rayon pool has no join API.
/// Returns a JS error while owners remain open or initialization is in progress.
/// Closing an individual owner does not close this pool. After successful pool
/// close, do not reuse the module/memory; terminate its entire Worker subtree.
#[doc(hidden)]
#[cfg(all(target_arch = "wasm32", feature = "wasm-threads"))]
pub fn close_thread_pool() -> Result<(), wasm_bindgen::JsValue> {
    execution::close_thread_pool()
}


/// Independent QR control metadata; it contains no borrowed image or scratch storage.
#[derive(Clone, Debug, PartialEq, Eq)]
/// QR controls: corrections 0–3706; FNC1 0=absent, 1=first, 2=second position.
/// Structured append is absent as index/parity -1 and count 0, otherwise
/// index 0..count (exclusive), count 1–16 and parity 0–255. A second-position
/// application indicator is 0–99, 165–190 or 197–222; otherwise it is -1.
pub struct QRInfo {
/// Model-specific symbol version: Model 1 (1–14), Model 2 (1–40), or Micro (1–4).
    pub version: i32,
/// Correction level: L, M, Q, H or `DETECTION_ONLY` for Micro version 1.
    pub error_correction: &'static str,
/// QR data-mask index 0–7; -1 when absent.
    pub mask: i32,
/// Number of codewords corrected by error correction, not a confidence score.
    pub corrected_codewords: i32,
/// QR FNC1 mode: 0 absent, 1 first position, 2 second position.
    pub fnc1: i32,
/// Application indicator; -1 when absent.
    pub application_indicator: i32,
/// Structured-append segment index; -1 when absent.
    pub sequence_index: i32,
/// Structured-append segment count; zero when absent.
    pub sequence_count: i32,
/// QR structured-append parity byte; -1 when absent.
    pub sequence_parity: i32,
    /// Observed physical QR model, never inferred from the request.
    pub subtype: QrSubtype,
}

/// Independent Data Matrix payload and symbol controls; bytes need not be UTF-8.
#[derive(Clone, Debug, PartialEq, Eq)]
/// Supported layouts are ECC200 square 10–144 modules and rectangles
/// 8x18, 8x32, 12x26, 12x36, 16x36 and 16x48 (rows x columns), including borders.
/// ECI is -1 or 0–999999; macro_kind is 0, 5 or 6. Append absence is index/file
/// ID -1 and count 0; presence uses count 2–16, zero-based index and file ID
/// 1–64516. Payload is at most 4096 bytes; text, when available, is at most
/// 8192 UTF-8 bytes and may contain NUL and controls. Absent ECI supplies text
/// only for ASCII bytes. Recognized ECI assignments are 0–35 except 14 and 19,
/// plus 170; unsupported assignments preserve bytes but make text unavailable.
/// Declared encodings are validated, not replacement-decoded: malformed text
/// can reject decoding. has_text=false yields an empty Barcode.text without
/// implying an empty payload; has_text=true can also describe valid empty text.
pub struct DataMatrixInfo {
/// Copied decoded payload bytes, independent of text interpretation.
    pub payload_bytes: Vec<u8>,
/// Whether the complete payload has text under the interpretation policy above.
    pub has_text: bool,
/// Symbol height in modules/rows, excluding quiet zone; zero in absent C metadata.
    pub rows: i32,
/// Symbol width in modules, including border but excluding quiet zone.
    pub columns: i32,
/// Extended Channel Interpretation assignment 0–999999; -1 when absent.
    pub eci: i32,
/// First-position FNC1/GS1 flag; true exactly when fnc1_position is 1.
    pub gs1: bool,
/// Corrected codeword count 0–2178, not a confidence score.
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
    pub reader_programming: bool,
/// FNC1 position: 0 absent, 1 first, 2 second.
    pub fnc1_position: i32,
/// Second-position indicator 66–91, 98–123 or 130–229; otherwise -1.
    pub application_indicator: i32,
}

/// Observed PDF417 variant; all three use the PDF417 family identifier.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Pdf417Variant {
/// Full PDF417 with both row indicators and stop pattern.
    Full,
/// Compact PDF417 representation of the PDF417 symbology.
    Compact,
/// MicroPDF417 with RAP framing.
    Micro,
}

impl Pdf417Variant {
    /// Maps an observed variant to its selectable standalone subtype.
    pub const fn subtype(self) -> Pdf417Subtype {
        match self {
            Self::Full | Self::Compact => Pdf417Subtype::Standard,
            Self::Micro => Pdf417Subtype::MicroPdf417,
        }
    }
}

/// Independent Macro PDF417 metadata for one segment, without automatic assembly.
#[derive(Clone, Debug, PartialEq, Eq)]
/// Segment index is 0–99998. File ID contains 3–2784 ASCII bytes in groups
/// of three decimal digits, each group 000–899, not arbitrary user text.
/// At most 928 optional raw codewords (each 0–928) are preserved, without reassembly.
pub struct Pdf417MacroInfo {
/// Macro PDF417 segment number.
    pub segment_index: u32,
    /// Canonical three-decimal-digit groups for the file-ID codewords.
    pub file_id: String,
/// Whether this is the final Macro PDF417 segment.
    pub last_segment: bool,
/// Copied raw optional Macro codewords, at most 928 values each in 0–928.
    pub optional_fields: Vec<u16>,
}

/// Independent PDF417-family payload, correction and control metadata.
#[derive(Clone, Debug, PartialEq, Eq)]
/// Full/Compact layouts use 3–90 logical rows, 1–30 data-codeword columns and
/// correction level 0–8. rows*columns is at most 928 and exceeds parity+1;
/// parity is 2<<level. Micro uses its catalogued row/column/parity layout
/// and has no correction level. corrected_codewords never exceeds parity.
/// Payload has 0–4096 exact bytes, independently of optional text (0–8192
/// UTF-8 bytes, possibly NUL/controls). has_text=false requires empty
/// Barcode.text; available empty text is distinct from unavailable text.
/// At most 928 ECI controls preserve encounter order with nondecreasing offsets
/// in 0..=payload_bytes.len(). Tuples contain byte offset, control, assignment:
/// 927/0–899, 926/900–810899 or 925/810900–811799. eci is the last 927
/// assignment, or None. Available text permits only charset controls 3 or 26;
/// unsupported interpretation leaves the authoritative binary payload intact.
pub struct Pdf417Info {
/// Copied exact payload bytes, 0–4096 bytes, independent of text interpretation.
    pub payload_bytes: Vec<u8>,
/// Whether the complete payload has text; false requires an empty Barcode.text.
    pub has_text: bool,
/// Full, Compact or Micro PDF417 representation (C: 1, 2, 3; zero absent).
    pub variant: Pdf417Variant,
/// Logical symbol row count, not physical height in modules or pixels.
    pub rows: u16,
/// Data-codeword columns excluding row indicators, not physical module width.
    pub columns: u16,
/// Full/Compact correction level 0–8; None for MicroPDF417.
    pub error_correction_level: Option<u8>,
/// Parity codewords: 2<<level for Full/Compact, catalogued parity for Micro.
    pub error_correction_codewords: u16,
/// Corrected codewords, at most error_correction_codewords; not confidence.
    pub corrected_codewords: u16,
/// Last charset (927) assignment, or None if no charset control was present.
    pub eci: Option<u32>,
    /// Up to 928 (payload-byte offset, ECI control codeword, assignment) tuples; ranges above.
    pub eci_controls: Vec<(usize, u16, u32)>,
/// Whether a reader-initialization control is present.
    pub reader_initialization: bool,
/// Optional Macro PDF417 segmentation metadata; no reassembly is performed.
    pub macro_info: Option<Pdf417MacroInfo>,
}

impl Pdf417Info {
    /// Derives physical subtype from variant; no second stored or writable tag.
    pub const fn subtype(&self) -> Pdf417Subtype { self.variant.subtype() }
}

/// Independent ordinary Aztec bytes and controls. Controls are metadata, not
/// reader commands or instructions to assemble several images.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct AztecInfo {
    /// Exact decoded payload octets, including embedded NUL and GS separators.
    pub payload_bytes: Vec<u8>,
    /// Whether the stream has a supported strict text projection, possibly empty.
    pub has_text: bool,
    /// True for Compact; false for Full-Range.
    pub compact: bool,
    /// Number of encoded layers (Compact 1–4, Full-Range 1–32).
    pub layers: u8,
    /// Data codewords indicated by the independently corrected mode message.
    pub data_codewords: u16,
    /// Changed payload-stream codewords; excludes mode correction.
    pub corrected_codewords: u16,
    /// Changed mode-message nibbles.
    pub mode_corrected_codewords: u8,
    /// Ordered ECI transitions as (payload byte offset, assignment).
    pub eci_controls: Vec<(usize, u32)>,
    /// Whether a first-position FNC1 control was present.
    pub gs1: bool,
    /// Whether the mode declares reader initialization.
    pub reader_initialization: bool,
    /// Zero-based structured-append index, or −1 if absent.
    pub sequence_index: i32,
    /// Structured-append part count (2–26), or zero if absent.
    pub sequence_count: u32,
    /// Exact optional structured-append identifier, without its delimiters.
    pub sequence_id_bytes: Vec<u8>,
}

/// Independent MaxiCode message bytes and controls. Mode 6 is inert
/// scanner-programming data; no interpretation or action is performed.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct MaxiCodeInfo {
    /// Modes 2/3 contain only the secondary message; no carrier digits are injected.
    pub payload_bytes: Vec<u8>,
    /// Whether the counted text projection is available, possibly empty.
    pub has_text: bool,
    /// Encoded MaxiCode mode, 2 through 6.
    pub mode: u8,
    /// Exact postal code (including leading zeroes/space padding) in modes 2/3.
    pub postal_code: Option<String>,
    /// Three-digit country code in modes 2/3.
    pub country_code: Option<String>,
    /// Three-digit service class in modes 2/3.
    pub service_class: Option<String>,
    /// Changed six-bit codewords in the primary correction block.
    pub primary_corrected_codewords: u8,
    /// Changed six-bit codewords summed across both secondary correction blocks.
    pub secondary_corrected_codewords: u8,
    /// Ordered ECI transitions as (payload byte offset, assignment).
    pub eci_controls: Vec<(usize, u32)>,
    /// Zero-based append part, or −1 when absent.
    pub sequence_index: i32,
    /// Append count (2–8), or zero when absent. Parts are not assembled.
    pub sequence_count: u32,
}

/// Independent exact AIM DotCode data, separate from any available text view.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct DotCodeInfo {
    /// Exact scanner bytes, including any interior NUL and GS separators.
    pub payload_bytes: Vec<u8>,
    /// Whether the common text is available, including an available empty string.
    pub has_text: bool,
    /// Odd row count in the canonical fold, excluding quiet support.
    pub rows: u16,
    /// Even column count in the canonical fold, excluding quiet support.
    pub columns: u16,
    /// Observed arithmetic mask 0–3; does not report corner priming.
    pub mask: u8,
    /// Corrected words, excluding intentional corner priming.
    pub corrected_codewords: u16,
    /// Whether the message uses GS1 scanner data.
    pub gs1: bool,
    /// Whether reader programming is marked. Barry never executes the payload.
    pub reader_programming: bool,
    /// Optional two ASCII format digits, including a leading zero.
    pub macro_format: Option<[u8; 2]>,
    /// Ordered `(byte offset, assignment)` ECI transitions, including equal offsets.
    pub eci_controls: Vec<(usize, u32)>,
    /// One-based structured-append part index, present only with its count.
    pub sequence_index: Option<u8>,
    /// Total structured-append parts, 2–35. Parts are not assembled.
    pub sequence_count: Option<u8>,
}

/// Independent exact Han Xin message and observed symbol metadata.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct HanXinInfo {
    /// Exact octets, including any embedded NUL or transmitted GS separator.
    pub payload_bytes: Vec<u8>,
    /// Whether the common text is available, including an available empty string.
    pub has_text: bool,
    /// Observed version, 1–84.
    pub version: u8,
    /// Observed correction level, 1–4.
    pub level: u8,
    /// Observed data mask, 0–3.
    pub mask: u8,
    /// Changed codewords summed over the payload protection blocks.
    pub corrected_codewords: u16,
    /// Whether the message uses BWIPP-profile GS1 framing.
    pub gs1: bool,
    /// Ordered `(payload byte offset, assignment)` controls, including shared offsets.
    pub eci_controls: Vec<(usize, u32)>,
}

/// Compact retail metadata; the suffix digits are counted in the owned text.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct EanUpcInfo {
    /// Physical subtype of the primary barcode, independent of the suffix.
    pub subtype: EanUpcSubtype,
    /// Zero when absent, otherwise two or five trailing ASCII digits.
    pub supplement_length: u8,
}

impl EanUpcInfo {
    pub(crate) fn valid_bytes(self, text: &[u8]) -> bool {
        matches!(self.supplement_length, 0 | 2 | 5)
            && text.len() == self.subtype.primary_len() + usize::from(self.supplement_length)
            && text.iter().all(u8::is_ascii_digit)
            && match self.subtype {
                EanUpcSubtype::Ean13 => text[0] != b'0',
                EanUpcSubtype::UpcE => matches!(text[0], b'0' | b'1'),
                _ => true,
            }
    }
}

/// Physical ITF subtype accompanying complete counted ASCII digits.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct ItfInfo {
    /// Observed physical variant, never inferred from IATA digit length.
    pub subtype: ItfSubtype,
}

impl ItfInfo {
    pub(crate) fn valid_bytes(self, text: &[u8]) -> bool {
        let length = text.len();
        if !text.iter().all(u8::is_ascii_digit) { return false; }
        let gtin14 = || length == 14 && text.iter().enumerate()
            .map(|(i, &digit)| u32::from(digit - b'0') * if i % 2 == 0 { 3 } else { 1 })
            .sum::<u32>() % 10 == 0;
        match self.subtype {
            ItfSubtype::Standard => (2..=128).contains(&length) && length % 2 == 0 && !gtin14(),
            ItfSubtype::Iata2Of5 => (1..=81).contains(&length),
            ItfSubtype::Itf14 => gtin14(),
        }
    }
}

/// Barcode snapshot independent of scanner reuse and destruction.
/// Bounds are image-clipped and nonempty; corners remain unclipped, finite and
/// clockwise in image coordinates, starting at minimum (y,x). Payload alphabets
/// and byte counts are format-specific, not normalized or whitespace-trimmed:
/// EAN/UPC preserves the exact 13/8/12/8 primary digits and any verified
/// two- or five-digit supplement without separators; Code128 preserves
/// Latin-1 codepoints in at most 256 UTF-8 bytes; Code39 has 1–64 basic-alphabet
/// bytes without Full ASCII expansion/checksum stripping; Code93 has 1–120
/// ASCII bytes including controls; Standard ITF has 2–128 even-count digits,
/// IATA 2 of 5 has 1–81 digits, and ITF-14 has a valid GTIN check. Leading zeros
/// are data.
#[derive(Clone, Debug, PartialEq)]
pub struct Barcode {
/// Copied counted UTF-8 text; NUL and controls are data, not terminators.
/// Linear text is nonempty; matrix text may be empty. The binary families'
/// text is empty when `has_text` is false; exact bytes remain in their metadata.
    pub text: String,
/// Canonical format identifier (C uses the numeric Symbology discriminant).
    pub symbology: String,
/// Left image-coordinate bound in pixels (inclusive).
    pub left: u32,
/// Top image-coordinate bound in pixels (inclusive).
    pub top: u32,
/// Right image-coordinate bound in pixels (exclusive).
    pub right: u32,
/// Bottom image-coordinate bound in pixels (exclusive).
    pub bottom: u32,
/// Unclipped finite x,y pairs, clockwise from minimum (y,x); x right, y down.
    pub corners: [f64; 8],
/// Supporting physical lines: 2..=scanlines for linear; matrix formats use 1.
    pub votes: u32,
/// Tested linear scanlines, at most 21; matrix formats use zero.
    pub scanlines: u32,
/// Finite nonnegative dimensionless recognition residual, not calibrated confidence.
    pub fit_error: f64,
/// QR-only metadata; absent for other formats.
    pub qr_info: Option<QRInfo>,
/// Data Matrix-only copied byte payload and control metadata.
    pub data_matrix_info: Option<DataMatrixInfo>,
/// PDF417/MicroPDF417-only payload and control metadata.
    pub pdf417_info: Option<Pdf417Info>,
/// Aztec-only independent payload and control metadata.
    pub aztec_info: Option<AztecInfo>,
/// MaxiCode-only independent bytes and carrier/control metadata.
    pub maxicode_info: Option<MaxiCodeInfo>,
/// GS1 DataBar-only primary, linkage and separate packet metadata.
    pub data_bar_info: Option<DataBarInfo>,
/// AIM DotCode-only independent bytes and control metadata.
    pub dotcode_info: Option<DotCodeInfo>,
    /// Han Xin-only independent bytes and control metadata.
    pub han_xin_info: Option<HanXinInfo>,
    /// EAN/UPC-only physical subtype and counted suffix length.
    pub ean_upc_info: Option<EanUpcInfo>,
    /// ITF-only physical subtype of the counted digit text.
    pub itf_info: Option<ItfInfo>,
}

impl Barcode {
    /// Return only the verified supplemental digits from this result's owned
    /// text, or None for an absent suffix or inconsistent caller-edited fields.
    pub fn ean_upc_supplement(&self) -> Option<&str> {
        let info = self.ean_upc_info?;
        if self.symbology != "EAN_UPC" || info.supplement_length == 0 || !info.valid_bytes(self.text.as_bytes()) {
            return None;
        }
        self.text.get(info.subtype.primary_len()..)
    }
}

/// Independent possibly partial decoding output and whole-call timing.
#[derive(Clone, Debug, PartialEq)]
pub struct DecodingResult {
/// Independent snapshots; subsequent calls and owner destruction cannot mutate these records.
    pub barcodes: Vec<Barcode>,
/// Whether the configured fixed passes finished; does not promise exhaustive detection.
    pub complete: bool,
/// Why execution stopped; partial records remain usable on a deadline.
    pub stop_reason: LocalizationStop,
    /// Includes validation and result snapshot copying, not construction.
    pub elapsed_ms: f64,
    /// Localization milliseconds; native execution measures the union of active
    /// localization intervals across participants, not time from public entry.
    /// Validation/preflight and inactive waits are excluded; supplied decoding is zero.
    pub localization_ms: f64,
    /// Actual caller-inclusive execution allocation and activity for this call.
    pub execution: ExecutionInfo,
}

/// Independent barcode-body geometry. Supplied decoding uses corners only, not bounds.
/// Output bounds are nonempty and image-clipped; corners are finite and unclipped,
/// clockwise from minimum (y,x). Supplied corners may be outside the image and
/// use either winding/start, but must follow a strictly convex perimeter with
/// area greater than 1e-9 square pixels; decoding canonicalizes their order.
#[derive(Clone, Debug, PartialEq)]
pub struct Region {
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

/// Stable stop codes shared with the C transport.
#[repr(u32)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum LocalizationStop {
/// Configured fixed search passes finished; not an exhaustive-coverage claim.
    Complete = 0,
/// Original total-call deadline reached; returned records may be partial.
    Deadline = 1,
/// Configured region/result cap reached.
    RegionLimit = 2,
/// Fixed internal work limit reached.
    WorkLimit = 3,
}


/// Independent possibly partial localization proposals and call metrics.
#[derive(Clone, Debug, PartialEq)]
pub struct LocalizationResult {
/// Independent barcode-body proposals in image-pixel coordinates.
    pub regions: Vec<Region>,
    /// True only when the fixed search passes finished, not exhaustive coverage.
    pub complete: bool,
/// Why execution stopped; partial records remain usable on a deadline.
    pub stop_reason: LocalizationStop,
/// Total elapsed milliseconds including validation and result snapshot conversion.
    pub elapsed_ms: f64,
/// Caller-inclusive execution allocation and observed activity.
    pub execution: ExecutionInfo,
}

/// Committed slot count, terminal reason and localization milliseconds before result snapshot finalization.
#[derive(Clone, Copy)]
struct RunState {
    count: usize,
    stop_reason: LocalizationStop,
    localization_ms: f64,
}

impl RunState {
    /// Completed no-search state with no committed records or localization work.
    fn empty() -> Self {
        Self { count: 0, stop_reason: LocalizationStop::Complete, localization_ms: 0.0 }
    }
    /// Empty expired state; callers retain deadline precedence over no-search completion.
    fn deadline() -> Self {
        Self { count: 0, stop_reason: LocalizationStop::Deadline, localization_ms: 0.0 }
    }
}

/// Configure a Wasm owner only after its execution environment has been initialized.
#[cfg(target_arch = "wasm32")]
fn configured_execution(options: ExecutionOptions) -> Result<ExecutionOwner, ScanError> {
    let _ = perf_counter();
    let available = ExecutionOwner::available_participants();
    let requested = if options.max_participants == 0 { available.min(2) } else { options.max_participants };
    if requested == 0 || requested > available {
        return Err(ScanError::InvalidExecutionOptions);
    }
    Ok(ExecutionOwner::new(requested))
}

#[cfg(not(target_arch = "wasm32"))]
fn native_execution(options: ExecutionOptions) -> Result<ExecutionOwner, InitError> {
    // Establish the native origin before any later wrapper-entry correlation.
    let _ = perf_counter();
    ExecutionOwner::try_new(options)
}

#[cfg(not(target_arch = "wasm32"))]
fn configured_execution(options: ExecutionOptions) -> Result<ExecutionOwner, ScanError> {
    native_execution(options).map_err(|error| match error {
        InitError::InvalidExecutionOptions { .. } => ScanError::InvalidExecutionOptions,
        _ => panic!("execution setup failed: {error}"),
    })
}

/// Resolves None to deployment support and rejects unsupported members atomically, never silently narrowing a request.
fn resolve_symbologies(requested: Option<SymbologySelection>, supported: SymbologySet) -> Result<SymbologySelection, ScanError> {
    let requested = requested.unwrap_or_else(|| supported.into());
    if !requested.enabled.is_subset_of(supported) { return Err(ScanError::UnsupportedSymbologies); }
    Ok(requested)
}

/// Validates finite original-entry clock arithmetic without restarting the budget; JNI duration correlation may precede native origin.
fn checked_budget(started: f64, budget_ms: u64) -> Result<(), ScanError> {
    // Duration-correlated JNI entries can precede this process-relative origin.
    // Browser senders validate capture/dispatch ordering in their own realm;
    // independent timer coarsening prevents a receiver-side future comparison.
    if !started.is_finite()
        || (cfg!(not(target_arch = "wasm32")) && started > perf_counter())
        || (budget_ms != 0 && !(started + budget_ms as f64 / 1000.0).is_finite())
    {
        return Err(ScanError::InvalidDecodingOptions);
    }
    Ok(())
}

/// Borrow an already validated grayscale frame without copying or retaining its pixels.
fn frame_image(data: &[u8], width: u32, height: u32, stride: usize) -> MatrixImage<'_> {
    MatrixImage { pixels: crate::image::BarryGray::new(data),
        width: i64::from(width), height: i64::from(height), stride: stride as i64 }
}

/// Recoverable request-validation errors; an invalid request does not consume the owner.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ScanError {
/// Zero/oversized dimensions or more than 100 million pixels.
    InvalidDimensions,
/// Stride is smaller than width or outside the supported integer range.
    InvalidStride,
/// Counted image bytes do not cover the last pixel, or size arithmetic overflows.
    BufferTooSmall,
/// Localization cap outside 1–128.
    InvalidLocalizationOptions,
/// Invalid decode cap or original-entry/budget clock arithmetic.
    InvalidDecodingOptions,
/// Nonfinite, degenerate or nonconvex supplied corners.
    InvalidDecodingRegion,
/// More than 128 supplied quadrilaterals.
    TooManyDecodingRegions,
/// Unknown format bits in a request.
    InvalidSymbologySet,
/// Known formats not supported by this deployment.
    UnsupportedSymbologies,
/// Requested positive participation exceeds available CPUs.
    InvalidExecutionOptions,
}

impl fmt::Display for ScanError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(match self {
            Self::InvalidDimensions => "invalid image dimensions",
            Self::InvalidStride => "invalid stride",
            Self::BufferTooSmall => "image buffer too small",
            Self::InvalidLocalizationOptions => "invalid localization options",
            Self::InvalidDecodingOptions => "invalid decoding options",
            Self::InvalidDecodingRegion => "invalid decoding region",
            Self::TooManyDecodingRegions => "at most 128 decoding regions required",
            Self::InvalidSymbologySet => "invalid symbology set",
            Self::UnsupportedSymbologies => "requested symbologies are unsupported by this deployment",
            Self::InvalidExecutionOptions => "participant limit must not exceed available CPUs",
        })
    }
}
impl Error for ScanError {}

/// Sequential, creator-thread-confined whole-image scanner with reusable scratch and persistent helpers.
/// Drop drains helpers before releasing scratch. Returned independent snapshots never alias this owner.
/// Request-validation errors return ScanError without consuming the owner.
/// Internal execution/invariant failures panic rather than becoming ScanError.
/// Unwinding an admitted execution drains image readers and poisons execution;
/// do not catch that panic and reuse the scanner for another image. Drop remains
/// the cleanup path. Shared helpers retire only after their last owner closes.
pub struct Scanner {
    records: RecordPool,
    execution: ExecutionOwner,
    workspace: PortableWorkspace,
    #[cfg(all(feature = "c-abi", not(target_arch = "wasm32")))]
    inputs: BarryRegionInputs,
    supported: SymbologySet,
}

impl Default for Scanner {
    fn default() -> Self {
        Self::new()
    }
}

impl Scanner {
/// Allocates default execution and reusable model/search scratch outside call timing.
    /// Panics if default execution allocation fails.
    pub fn new() -> Self {
        Self::with_execution_options(ExecutionOptions::default())
            .expect("default execution allocation failed")
    }

    /// Configures caller-inclusive participation before any image-call clock.
    /// Zero uses min(2, available CPUs); an unavailable positive limit is an error.
    /// Returns InvalidExecutionOptions above CPU availability. Execution setup
    /// (CPU query, worker creation or a failed shared pool) can panic; this Result
    /// reports invalid options, not every construction failure.
    pub fn with_execution_options(options: ExecutionOptions) -> Result<Self, ScanError> {
        Ok(Self::from_execution(configured_execution(options)?))
    }

    /// Open with default native execution, returning operational startup failures.
    #[cfg(not(target_arch = "wasm32"))]
    pub fn try_new() -> Result<Self, InitError> {
        Self::try_with_execution_options(ExecutionOptions::default())
    }

    /// Open on the calling thread. Invalid limits, CPU discovery and worker
    /// startup failures are reported separately. Allocator aborts and internal
    /// invariant failures are not recoverable initialization errors.
    #[cfg(not(target_arch = "wasm32"))]
    pub fn try_with_execution_options(options: ExecutionOptions) -> Result<Self, InitError> {
        native_execution(options).map(Self::from_execution)
    }

    fn from_execution(execution: ExecutionOwner) -> Self {
        let mut records = RecordPool::new();
        let mut scanner = Self {
            execution,
            workspace: PortableWorkspace::new(&mut records),
            #[cfg(all(feature = "c-abi", not(target_arch = "wasm32")))]
            inputs: BarryRegionInputs::new(&mut records),
            records,
            supported: SymbologySet::ALL,
        };
        scanner.execution.bind_workspace(&mut scanner.workspace);
        scanner
    }

/// Returns this owner’s actual deployment capability, not a requested filter.
    pub fn supported_symbologies(&self) -> SymbologySet { self.supported }

    /// Reports allocation without performing inference or resetting call metrics.
    pub fn execution_info(&self) -> ExecutionInfo { self.execution.execution_info() }

    /// Borrows grayscale bytes until return. Results own all text and geometry.
    /// One original clock includes validation, localization, decoding and output copying.
    /// Finite scans reserve time for decode and finalization; zero means unlimited.
    /// A valid 1-ms request returns an empty deadline result after validation.
    /// Validation errors preserve this owner; internal failures panic as described
    /// on Scanner. All admitted readers drain before return or unwind.
    pub fn scan_gray(
        &mut self, data: &[u8], width: u32, height: u32, stride: usize,
        options: ScanOptions,
    ) -> Result<DecodingResult, ScanError> {
        self.scan_gray_from_entry(data, width, height, stride, options, perf_counter())
    }

    /// Scan the visible pixels of a checked frame. Geometry is local to that
    /// frame; apply any crop origin or display transform only when presenting it.
    pub fn scan_frame(
        &mut self, frame: GrayFrame<'_>, options: ScanOptions,
    ) -> Result<DecodingResult, ScanError> {
        let started = perf_counter();
        self.scan_from_entry(|| Ok(frame), options, started)
    }

    /// Transport entry: `started` precedes wrapper validation/upload and uses
    /// `transport_now`'s clock domain. After converting result snapshots, call the
    /// result's `finish_at` before publishing its timing/completion fields.
    #[doc(hidden)]
    #[cfg(any(feature = "jni", target_arch = "wasm32"))]
    pub fn scan_gray_at(
        &mut self, data: &[u8], width: u32, height: u32, stride: usize,
        options: ScanOptions, started: f64,
    ) -> Result<DecodingResult, ScanError> {
        self.scan_gray_from_entry(data, width, height, stride, options, started)
    }

/// Validates the complete request before admitting a frame; result snapshot conversion spends the original deadline.
    fn scan_gray_from_entry(
        &mut self, data: &[u8], width: u32, height: u32, stride: usize,
        options: ScanOptions, started: f64,
    ) -> Result<DecodingResult, ScanError> {
        self.scan_from_entry(|| GrayFrame::strided(data, width, height, stride), options, started)
    }

    // Defer raw frame construction until after option checks, preserving error
    // precedence. A GrayFrame supplied by the caller already proves its extent.
    fn scan_from_entry<'a>(
        &mut self, frame: impl FnOnce() -> Result<GrayFrame<'a>, ScanError>,
        options: ScanOptions, started: f64,
    ) -> Result<DecodingResult, ScanError> {
        validate_decoding_options(options.budget_ms, options.max_regions)?;
        checked_budget(started, options.budget_ms)?;
        let requested = resolve_symbologies(options.symbologies, self.supported)?;
        let (data, width, height, stride) = frame()?.parts();
        let deadline = decoding_deadline(started, options.budget_ms);
        let state = self.scan_until(data, width, height, stride, options, requested, deadline);
        let barcodes = if state.count == 0 {
            Vec::new()
        } else {
            own_barcodes(&self.records, &self.workspace.decoder, state.count, width, height)
        };
        Ok(finish_decoding(barcodes, state, started, options.budget_ms, self.execution.execution_info()))
    }

    /// Geometry-only fixed composite localization. Zero means unlimited; finite
    /// timeouts reserve the final 1 ms for result snapshots. A valid budget of
    /// 1 ms returns an empty deadline result after validation.
    pub fn find_regions_gray(
        &mut self, data: &[u8], width: u32, height: u32, stride: usize,
        options: LocalizationOptions,
    ) -> Result<LocalizationResult, ScanError> {
        self.find_regions_gray_from_entry(data, width, height, stride, options, perf_counter())
    }

    /// Localize on a checked frame, returning proposals but no decoded payloads.
    pub fn find_regions_frame(
        &mut self, frame: GrayFrame<'_>, options: LocalizationOptions,
    ) -> Result<LocalizationResult, ScanError> {
        let started = perf_counter();
        self.find_from_entry(frame, options, started)
    }

    /// Uses the original transport entry, including validation/upload. Finalize
    /// the result with `finish_at` after transport-side output conversion.
    #[doc(hidden)]
    #[cfg(any(feature = "jni", target_arch = "wasm32"))]
    pub fn find_regions_gray_at(
        &mut self, data: &[u8], width: u32, height: u32, stride: usize,
        options: LocalizationOptions, started: f64,
    ) -> Result<LocalizationResult, ScanError> {
        self.find_regions_gray_from_entry(data, width, height, stride, options, started)
    }

/// Localizes under the original deadline, validates pooled output and detaches geometry before timing publication.
    fn find_regions_gray_from_entry(
        &mut self, data: &[u8], width: u32, height: u32, stride: usize,
        options: LocalizationOptions, started: f64,
    ) -> Result<LocalizationResult, ScanError> {
        self.find_from_entry(GrayFrame::strided(data, width, height, stride)?, options, started)
    }

    fn find_from_entry(
        &mut self, frame: GrayFrame<'_>, options: LocalizationOptions, started: f64,
    ) -> Result<LocalizationResult, ScanError> {
        let (data, width, height, stride) = frame.parts();
        validate_localization_options(options)?;
        checked_budget(started, options.budget_ms)?;
        let requested = resolve_symbologies(options.symbologies, self.supported)?;
        let deadline = localization_deadline(started, options.budget_ms);
        let state = self.find_regions_until(data, width, height, stride, options, requested, deadline);
        let mut regions = Vec::with_capacity(state.count);
        if state.count != 0 {
            let localizer = &self.workspace.localizer;
            for index in 0..state.count {
                let record = localizer.slots.get(&self.records, index as i64);
                let record = record.borrow();
                validate_region(&record, width, height);
                regions.push(own_region(&record));
            }
        }
        let mut result = LocalizationResult {
            regions,
            complete: state.stop_reason == LocalizationStop::Complete,
            stop_reason: state.stop_reason,
            elapsed_ms: 0.0,
            execution: self.execution.execution_info(),
        };
        finalize_localization(&mut result, started, options.budget_ms);
        Ok(result)
    }

    // C and Rust use the original public-entry clock, never a restarted budget.
/// Runs fixed localization passes under one deadline; an empty filter bypasses inference only after validation.
    fn find_regions_until(
        &mut self, data: &[u8], width: u32, height: u32, stride: usize,
        options: LocalizationOptions, requested: SymbologySelection, deadline: f64,
    ) -> RunState {
        self.execution.reset_call_metrics();
        self.workspace.set_symbologies(requested);
        if options.budget_ms == 1 || perf_counter() >= deadline {
            return RunState::deadline();
        }
        let families = requested.effective_families();
        if families.is_empty() { return RunState::empty(); }
        let (records, workspace) = (&mut self.records, &mut self.workspace);
        let Some(count) = self.execution.recognize_frame(frame_image(data, width, height, stride),
            deadline, families, FrameMode::Localize, move || workspace_find_regions(
                records, workspace, data, i64::from(width), i64::from(height),
                stride as i64, deadline, i64::from(options.max_regions),
            )) else { return RunState::deadline(); };
        let localizer = &self.workspace.localizer;
        let mut state = checked_state(
            count, localizer.count, localizer.slots.len(), options.max_regions as usize,
            localizer.complete, localizer.stop_code,
        );
        if state.stop_reason != LocalizationStop::RegionLimit && perf_counter() >= deadline {
            state.stop_reason = LocalizationStop::Deadline;
        }
        state
    }

/// Admits only validated frames, reuses persistent scratch and records deadline status after helper work drains.
    fn scan_until(
        &mut self, data: &[u8], width: u32, height: u32, stride: usize,
        options: ScanOptions, requested: SymbologySelection, deadline: f64,
    ) -> RunState {
        self.execution.reset_call_metrics();
        self.workspace.set_symbologies(requested);
        let admitted = perf_counter();
        if options.budget_ms == 1 || admitted >= deadline {
            return RunState::deadline();
        }
        let families = requested.effective_families();
        if families.is_empty() { return RunState::empty(); }
        let (records, workspace) = (&mut self.records, &mut self.workspace);
        let Some(count) = self.execution.recognize_frame(frame_image(data, width, height, stride),
            deadline, families, FrameMode::Scan, move || workspace_scan(
                records, workspace, data, i64::from(width), i64::from(height),
                stride as i64, deadline, i64::from(options.max_regions),
            )) else { return RunState::deadline(); };
        let decoder = &self.workspace.decoder;
        let mut state = checked_state(
            count, decoder.count, decoder.slots.len(), options.max_regions as usize,
            self.workspace.complete, self.workspace.stop_code,
        );
        assert!(self.workspace.localization_ms.is_finite() && self.workspace.localization_ms >= 0.0,
            "generated localization time is invalid");
        state.localization_ms = self.execution.localization_ms().unwrap_or(self.workspace.localization_ms);
        if perf_counter() >= deadline {
            state.stop_reason = LocalizationStop::Deadline;
        }
        state
    }
}

impl Drop for Scanner {
    /// Drain borrowed execution before retained workspace lanes are destroyed.
    fn drop(&mut self) {
        self.execution.close();
    }
}

/// Supplied-region decoding without performing whole-frame localization.
/// Creator-thread-confined and sequential, with reusable decoder scratch and
/// persistent helpers. Drop drains readers; returned records remain independent.
/// Validation errors preserve the owner. Internal execution/invariant failures
/// panic; an admitted execution unwind drains readers and poisons execution.
/// Do not catch such a panic and reuse the decoder for another image; drop it.
pub struct RegionDecoder {
    records: RecordPool,
    execution: ExecutionOwner,
    decoder: RegionDecoderKernel,
    inputs: BarryRegionInputs,
    supported: SymbologySet,
}

impl Default for RegionDecoder {
    /// Construct the same supplied-region owner and allocation as RegionDecoder::new.
    fn default() -> Self {
        Self::new()
    }
}

impl RegionDecoder {
    /// Allocates a default supplied-region decoder.
    /// Panics if default execution allocation fails.
    pub fn new() -> Self {
        Self::with_execution_options(ExecutionOptions::default())
            .expect("default execution allocation failed")
    }

    /// Configures participation without constructing whole-image localization.
    /// Zero selects min(2, available CPUs); larger positive values are allowed
    /// up to CPU availability, otherwise InvalidExecutionOptions is returned.
    /// Execution setup/worker failures can panic, just as for Scanner construction.
    pub fn with_execution_options(options: ExecutionOptions) -> Result<Self, ScanError> {
        Ok(Self::from_execution(configured_execution(options)?))
    }

    /// Open with default native execution.
    #[cfg(not(target_arch = "wasm32"))]
    pub fn try_new() -> Result<Self, InitError> {
        Self::try_with_execution_options(ExecutionOptions::default())
    }

    /// Open a supplied-region decoder on the calling thread, returning invalid
    /// limits and expected native startup failures. Allocator aborts and internal
    /// invariant failures are not recoverable initialization errors.
    #[cfg(not(target_arch = "wasm32"))]
    pub fn try_with_execution_options(options: ExecutionOptions) -> Result<Self, InitError> {
        native_execution(options).map(Self::from_execution)
    }

    fn from_execution(execution: ExecutionOwner) -> Self {
        let mut records = RecordPool::new();
        let mut decoder = Self {
            execution,
            decoder: RegionDecoderKernel::new(&mut records),
            inputs: BarryRegionInputs::new(&mut records),
            records,
            supported: SymbologySet::ALL,
        };
        decoder.execution.bind_decoder(&mut decoder.decoder);
        decoder
    }

/// Returns this owner’s actual supported format set.
    pub fn supported_symbologies(&self) -> SymbologySet { self.supported }

/// Returns allocation/current metrics without decoding or resetting metrics.
    pub fn execution_info(&self) -> ExecutionInfo { self.execution.execution_info() }

    /// Accepts up to 128 finite, nondegenerate convex quadrilaterals. Winding and
    /// start are canonicalized; corners remain unclipped and bounds are ignored.
    /// Empty input is valid and never performs localization.
    /// A zero budget is unlimited; positive budgets use one deadline with 3 ms
    /// reserved for finalization. Elapsed time always includes output copying.
    /// Supplied area must exceed 1e-9 square pixels. Every region is validated
    /// even with an empty format set or expired deadline. A valid 1-ms request
    /// returns an empty deadline result. Internal failures panic and admitted
    /// readers drain on unwind as described on RegionDecoder.
    pub fn decode_regions_gray(
        &mut self, data: &[u8], width: u32, height: u32, stride: usize,
        regions: &[Region], options: DecodeOptions,
    ) -> Result<DecodingResult, ScanError> {
        self.decode_regions_gray_from_entry(data, width, height, stride, regions, options,
            perf_counter())
    }

    /// Decode localization proposals in the same checked frame. Bounds are
    /// ignored; corners are validated even if the budget is already consumed.
    /// This is a new call with its own budget, not a continuation of localization.
    pub fn decode_regions_frame(
        &mut self, frame: GrayFrame<'_>, regions: &[Region], options: DecodeOptions,
    ) -> Result<DecodingResult, ScanError> {
        let started = perf_counter();
        self.decode_from_entry(|| Ok(frame), regions.iter().map(|r| &r.corners),
            canonical_corners, options, started)
    }

    /// Decode up to 128 checked, unclipped proposals without running localization.
    /// Misses produce no record; results are sorted by position and text, not
    /// input index. Do not zip outputs with proposals. For strict attribution,
    /// submit each proposal separately, with its own budget.
    pub fn decode_quads_frame(
        &mut self, frame: GrayFrame<'_>, quads: &[Quad], options: DecodeOptions,
    ) -> Result<DecodingResult, ScanError> {
        let started = perf_counter();
        self.decode_from_entry(|| Ok(frame), quads.iter().map(Quad::corners),
            Ok, options, started)
    }

    /// Uses entry captured before transport validation, upload and region
    /// conversion. Finalize timing with `finish_at` after output conversion.
    #[doc(hidden)]
    #[cfg(any(feature = "jni", target_arch = "wasm32"))]
    pub fn decode_regions_gray_at(
        &mut self, data: &[u8], width: u32, height: u32, stride: usize,
        regions: &[Region], options: DecodeOptions, started: f64,
    ) -> Result<DecodingResult, ScanError> {
        self.decode_regions_gray_from_entry(data, width, height, stride, regions, options, started)
    }

    /// Validates every supplied quadrilateral even if deadline/filter prevents decoding.
    fn decode_regions_gray_from_entry(
        &mut self, data: &[u8], width: u32, height: u32, stride: usize,
        regions: &[Region], options: DecodeOptions, started: f64,
    ) -> Result<DecodingResult, ScanError> {
        self.decode_from_entry(|| GrayFrame::strided(data, width, height, stride),
            regions.iter().map(|r| &r.corners), canonical_corners, options, started)
    }

    // Both proposal types stream references directly into the retained slab.
    // Raw Region corners need validation on every call; a Quad's private
    // canonical array can be borrowed as-is.
    fn decode_from_entry<'a, 'q, C: std::borrow::Borrow<[f64; 8]>>(
        &mut self, frame: impl FnOnce() -> Result<GrayFrame<'a>, ScanError>,
        corners: impl ExactSizeIterator<Item = &'q [f64; 8]>,
        canonical: impl Fn(&'q [f64; 8]) -> Result<C, ScanError>,
        options: DecodeOptions, started: f64,
    ) -> Result<DecodingResult, ScanError> {
        let budget_ms = options.budget_ms;
        validate_decoding_options(budget_ms, 128)?;
        checked_budget(started, budget_ms)?;
        let requested = resolve_symbologies(options.symbologies, self.supported)?;
        let (data, width, height, stride) = frame()?.parts();
        let count = corners.len();
        if count > 128 {
            return Err(ScanError::TooManyDecodingRegions);
        }
        let deadline = decoding_deadline(started, budget_ms);
        let prepare = budget_ms != 1 && perf_counter() < deadline
            && !requested.effective_families().is_empty();
        for (index, points) in corners.enumerate() {
            let points = canonical(points)?;
            if prepare {
                self.inputs.set(&self.records, index, points.borrow());
            }
        }
        let state = decode_until(&mut self.records, &self.execution, &mut self.decoder, &self.inputs,
            data, width, height, stride, count, deadline, requested);
        let barcodes = own_barcodes(&self.records, &self.decoder, state.count, width, height);
        Ok(finish_decoding(barcodes, state, started, budget_ms, self.execution.execution_info()))
    }
}

impl Drop for RegionDecoder {
    /// Drain supplied-frame readers before decoder scratch and inputs are destroyed.
    fn drop(&mut self) {
        self.execution.close();
    }
}

/// Run admitted supplied regions under the original absolute deadline and frame borrow.
///
/// Reset call metrics/record state before early exits. Empty formats/regions do
/// no search, but an already expired entry remains a deadline result. Validate
/// committed counts after the frame guard drains, then recheck deadline precedence.
fn decode_until(
    records: &mut RecordPool,
    execution: &ExecutionOwner,
    decoder: &mut RegionDecoderKernel, inputs: &BarryRegionInputs,
    data: &[u8], width: u32, height: u32, stride: usize,
    region_count: usize, deadline: f64, requested: SymbologySelection,
) -> RunState {
    execution.reset_call_metrics();
    decoder.set_symbologies(requested);
    if perf_counter() >= deadline {
        decoder.reset_records();
        return RunState::deadline();
    }
    let families = requested.effective_families();
    if families.is_empty() || region_count == 0 {
        decoder.reset_records();
        return RunState::empty();
    }
    let kernel = &mut *decoder;
    let Some(count) = execution.recognize_frame(frame_image(data, width, height, stride),
        deadline, families, FrameMode::DecodeRegions, move || region_decode(
            records, kernel, inputs, data, i64::from(width), i64::from(height),
            stride as i64, region_count, deadline,
        )) else {
            decoder.reset_records();
            return RunState::deadline();
        };
    let mut state = checked_state(count, decoder.count, decoder.slots.len(), region_count,
        decoder.complete, decoder.stop_code);
    if perf_counter() >= deadline {
        state.stop_reason = LocalizationStop::Deadline;
    }
    state
}

/// Checks generated counts and completion consistency before any record is published.
fn checked_state(
    count: i64, stored_count: i64, capacity: usize, limit: usize,
    complete: bool, stop_code: i64,
) -> RunState {
    assert_eq!(count, stored_count, "generated result count is inconsistent");
    let count = usize::try_from(count).expect("generated result count is negative");
    assert!(count <= limit && count <= capacity, "generated result count exceeds capacity");
    let stop_reason = match stop_code {
        0 => LocalizationStop::Complete,
        1 => LocalizationStop::Deadline,
        2 => LocalizationStop::RegionLimit,
        3 => LocalizationStop::WorkLimit,
        _ => panic!("generated stop reason is invalid"),
    };
    assert_eq!(complete, stop_reason == LocalizationStop::Complete,
        "generated completion is inconsistent");
    RunState { count, stop_reason, localization_ms: 0.0 }
}

/// Attach independent records to terminal state, then include finalization in the entry clock.
fn finish_decoding(
    barcodes: Vec<Barcode>, state: RunState, started: f64, budget_ms: u64, execution: ExecutionInfo,
) -> DecodingResult {
    let mut result = DecodingResult {
        barcodes,
        complete: state.stop_reason == LocalizationStop::Complete,
        stop_reason: state.stop_reason,
        elapsed_ms: 0.0,
        localization_ms: state.localization_ms,
        execution,
    };
    finalize_decoding(&mut result, started, budget_ms);
    result
}

/// Includes output-copy time in the original budget; deadline overrides earlier completion.
fn finish_timing(
    started: f64, finished: f64, budget_ms: u64, stop_reason: LocalizationStop,
) -> (f64, LocalizationStop) {
    let elapsed_ms = (finished - started) * 1000.0;
    let stop_reason = if budget_ms > 0 && elapsed_ms >= budget_ms as f64 {
        LocalizationStop::Deadline
    } else {
        stop_reason
    };
    (elapsed_ms, stop_reason)
}

/// Finalize decoding milliseconds; expiry overrides a prior complete/limit reason.
fn finalize_decoding(result: &mut DecodingResult, started: f64, budget_ms: u64) {
    (result.elapsed_ms, result.stop_reason) =
        finish_timing(started, perf_counter(), budget_ms, result.stop_reason);
    result.complete = result.stop_reason == LocalizationStop::Complete;
}

/// Finalize localization milliseconds and derive completion from the final stop reason.
fn finalize_localization(result: &mut LocalizationResult, started: f64, budget_ms: u64) {
    (result.elapsed_ms, result.stop_reason) =
        finish_timing(started, perf_counter(), budget_ms, result.stop_reason);
    result.complete = result.stop_reason == LocalizationStop::Complete;
}

#[cfg(any(feature = "jni", target_arch = "wasm32"))]
impl DecodingResult {
    /// Re-finalize after transport-side payload/geometry conversion, using the
    /// unchanged public-entry timestamp and budget. Publish scalar timing and
    /// completion only after this call; this does not restart the deadline.
    #[doc(hidden)]
    pub fn finish_at(&mut self, started: f64, budget_ms: u64) {
        finalize_decoding(self, started, budget_ms);
    }
}

#[cfg(any(feature = "jni", target_arch = "wasm32"))]
impl LocalizationResult {
    /// Includes transport-side conversion in elapsed time/deadline status.
    #[doc(hidden)]
    pub fn finish_at(&mut self, started: f64, budget_ms: u64) {
        finalize_localization(self, started, budget_ms);
    }
}

/// Checks grayscale shape and checked final-row extent before scratch admission.
fn validate_image(len: usize, width: u32, height: u32, stride: usize) -> Result<(), ScanError> {
    if width == 0 || height == 0 || width > 65535 || height > 65535
        || u64::from(width) * u64::from(height) > 100_000_000
    {
        return Err(ScanError::InvalidDimensions);
    }
    if stride < width as usize || i64::try_from(stride).is_err() {
        return Err(ScanError::InvalidStride);
    }
    let required = (height as usize - 1).checked_mul(stride)
        .and_then(|n| n.checked_add(width as usize))
        .ok_or(ScanError::BufferTooSmall)?;
    if required > len || i64::try_from(required).is_err() {
        return Err(ScanError::BufferTooSmall);
    }
    Ok(())
}

/// Keeps one absolute deadline, reserving the final millisecond for localization output.
fn localization_deadline(started: f64, budget_ms: u64) -> f64 {
    if budget_ms == 0 {
        return f64::INFINITY;
    }
    started + budget_ms.saturating_sub(1) as f64 / 1000.0
}

/// Keeps one absolute deadline, reserving three milliseconds for decode output.
fn decoding_deadline(started: f64, budget_ms: u64) -> f64 {
    if budget_ms == 0 {
        return f64::INFINITY;
    }
    started + budget_ms.saturating_sub(3) as f64 / 1000.0
}

/// Validate the localization slot cap; duration/original-entry checks are separate.
fn validate_localization_options(options: LocalizationOptions) -> Result<(), ScanError> {
    if !(1..=128).contains(&options.max_regions) {
        return Err(ScanError::InvalidLocalizationOptions);
    }
    Ok(())
}

/// Validate the decode slot cap without imposing a manufactured u64 budget ceiling.
fn validate_decoding_options(_budget_ms: u64, max_regions: u32) -> Result<(), ScanError> {
    if !(1..=128).contains(&max_regions) {
        return Err(ScanError::InvalidDecodingOptions);
    }
    Ok(())
}

/// Match Python's finite, strictly convex canonical polygon without clipping it.
/// Require area greater than 1e-9, positive image-coordinate winding and minimum
/// (y,x) first; invalid/degenerate coordinates fail before supplied decoding.
fn canonical_corners(corners: &[f64; 8]) -> Result<[f64; 8], ScanError> {
    if !corners.iter().all(|value| value.is_finite()) {
        return Err(ScanError::InvalidDecodingRegion);
    }
    let mut positive = true;
    let mut negative = true;
    for i in 0..4 {
        let a = i * 2;
        let b = ((i + 1) % 4) * 2;
        let c = ((i + 2) % 4) * 2;
        let cross = (corners[b] - corners[a]) * (corners[c + 1] - corners[b + 1])
            - (corners[b + 1] - corners[a + 1]) * (corners[c] - corners[b]);
        positive &= cross > 0.0;
        negative &= cross < 0.0;
    }
    let x = corners[0];
    let y = corners[1];
    let mut area = 0.0;
    for i in 1..3 {
        area += (corners[i * 2] - x) * (corners[(i + 1) * 2 + 1] - y)
            - (corners[i * 2 + 1] - y) * (corners[(i + 1) * 2] - x);
    }
    area /= 2.0;
    if area.abs() <= 1e-9 || !(positive || negative) {
        return Err(ScanError::InvalidDecodingRegion);
    }
    let order = if area < 0.0 { [3, 2, 1, 0] } else { [0, 1, 2, 3] };
    let mut first = 0;
    for i in 1..4 {
        let candidate = order[i] * 2;
        let current = order[first] * 2;
        if corners[candidate + 1] < corners[current + 1]
            || (corners[candidate + 1] == corners[current + 1]
                && corners[candidate] < corners[current])
        {
            first = i;
        }
    }
    Ok(std::array::from_fn(|i| corners[order[(first + i / 2) % 4] * 2 + i % 2]))
}

/// Checks generated half-open bounds before exposing copied geometry.
fn validate_bounds(left: i64, top: i64, right: i64, bottom: i64, width: u32, height: u32) {
    assert!(left >= 0 && top >= 0 && left < right && top < bottom
        && right <= i64::from(width) && bottom <= i64::from(height),
        "generated bounds are invalid");
}

/// Rejects noncanonical generated corners rather than silently repairing output.
fn validate_corners(corners: &[f64]) {
    let corners: &[f64; 8] = corners.try_into().expect("generated record must have eight corners");
    assert_eq!(canonical_corners(corners).expect("generated corners are invalid"), *corners,
        "generated corners are not canonical");
}

/// Validates generated bounds and canonical quadrilaterals before ownership conversion.
fn validate_region(record: &ProposalRegion, width: u32, height: u32) {
    validate_bounds(record.left, record.top, record.right, record.bottom, width, height);
    validate_corners(&record.corners);
}

/// Copies geometry out of pooled records so later scratch reuse cannot alter it.
fn own_region(record: &ProposalRegion) -> Region {
    Region {
        left: record.left as u32,
        top: record.top as u32,
        right: record.right as u32,
        bottom: record.bottom as u32,
        corners: std::array::from_fn(|i| record.corners[i]),
    }
}

/// Maps canonical family names to wire IDs; unknown output is an invariant failure.
fn symbology_id(symbology: &str) -> u32 {
    Symbology::from_name(symbology).expect("generated symbology is invalid") as u32
}

/// Enforces format-specific alphabet, length and applicable check-digit invariants before publication.
fn validate_text(text: &str, symbology: &str) {
    let valid = match symbology_id(symbology) {
        5 => !text.is_empty() && text.len() <= 256
            && text.chars().all(|value| u32::from(value) <= 255),
        6 => (1..=64).contains(&text.len()) && text.bytes().all(|value|
            b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-. $/+%".contains(&value)),
        7 => (1..=120).contains(&text.len()) && text.is_ascii(),
        10..=12 | 14 | 15 => text.len() <= 8192,
        16 => !text.is_empty() && text.len() <= databar::metadata::MAX_TEXT_BYTES && text.is_ascii(),
        17 => text.len() <= dotcode::MAX_TEXT_BYTES,
        18 | 19 => true, // The typed metadata checks the exact counted digit text.
        20 => text.len() <= hanxin::MAX_TEXT_BYTES,
        _ => unreachable!("invalid generated family"),
    };
    assert!(valid, "generated barcode payload is invalid");
}

/// Checks QR correction/control ranges and requires absent sentinels for other formats.
fn qr_metadata(record: &PortableBarcode) -> QRMetadata {
    let qr = QRMetadata {
        version: i32::try_from(record.qr_version).expect("invalid QR version"),
        level: i32::try_from(record.qr_level).expect("invalid QR level"),
        mask: i32::try_from(record.qr_mask).expect("invalid QR mask"),
        corrected_codewords: i32::try_from(record.qr_corrected_codewords).expect("invalid QR corrections"),
        fnc1: i32::try_from(record.qr_fnc1).expect("invalid QR FNC1"),
        application_indicator: i32::try_from(record.qr_application_indicator).expect("invalid QR application indicator"),
        sequence_index: i32::try_from(record.qr_sequence_index).expect("invalid QR sequence index"),
        sequence_count: i32::try_from(record.qr_sequence_count).expect("invalid QR sequence count"),
        sequence_parity: i32::try_from(record.qr_sequence_parity).expect("invalid QR sequence parity"),
        subtype: i32::try_from(record.qr_subtype).expect("invalid QR physical subtype"),
    };
    if record.symbology == "QR_CODE" {
        let physical = match (qr.subtype, qr.version, qr.level) {
            (1, 1..=14, 0..=3) => qr.fnc1 == 0 && (0..=396).contains(&qr.corrected_codewords),
            (2, 1..=40, 0..=3) => (0..=3706).contains(&qr.corrected_codewords),
            (3, version @ 1..=4, level) => {
                let maximum = match (version, level) {
                    (1, 4) => 0,
                    (2, 0) => 5,
                    (2, 1) | (3, 0) => 6,
                    (3, 1) | (4, 0) => 8,
                    (4, 1) => 10,
                    (4, 2) => 14,
                    _ => -1,
                };
                (0..=3).contains(&qr.mask) && (0..=maximum).contains(&qr.corrected_codewords)
                    && qr.fnc1 == 0 && qr.sequence_count == 0
            }
            _ => false,
        };
        assert!(record.qr_identity().valid() && physical && (0..=7).contains(&qr.mask) && (0..=2).contains(&qr.fnc1)
            && if qr.fnc1 == 2 { (0..=99).contains(&qr.application_indicator)
                || (165..=190).contains(&qr.application_indicator)
                || (197..=222).contains(&qr.application_indicator) }
               else { qr.application_indicator == -1 }, "generated QR metadata is invalid");
        assert!((qr.sequence_count == 0 && qr.sequence_index == -1 && qr.sequence_parity == -1)
            || ((1..=16).contains(&qr.sequence_count)
                && (0..qr.sequence_count).contains(&qr.sequence_index)
                && (0..=255).contains(&qr.sequence_parity)), "generated QR sequence is invalid");
    } else {
        assert_eq!(qr, QRMetadata::ABSENT, "generated linear QR metadata is invalid");
        assert_eq!(record.qr_size, 0, "foreign QR side");
    }
    qr
}

/// Detaches validated QR metadata, preserving absent-vs-present format identity.
fn own_qr_info(record: &PortableBarcode) -> Option<QRInfo> {
    if record.symbology != "QR_CODE" { return None; }
    Some(QRInfo {
        version: record.qr_version as i32,
        error_correction: ["L", "M", "Q", "H", "DETECTION_ONLY"][record.qr_level as usize],
        mask: record.qr_mask as i32,
        corrected_codewords: record.qr_corrected_codewords as i32,
        fnc1: record.qr_fnc1 as i32,
        application_indicator: record.qr_application_indicator as i32,
        sequence_index: record.qr_sequence_index as i32,
        sequence_count: record.qr_sequence_count as i32,
        sequence_parity: record.qr_sequence_parity as i32,
        subtype: QrSubtype::from_id(record.qr_subtype as u8).expect("invalid QR physical subtype"),
    })
}

/// Validates Data Matrix layouts, byte ranges, ECI and structured-append consistency.
/// Binary payloads may intentionally have no text; that case requires empty text.
fn dm_metadata(record: &PortableBarcode) -> DataMatrixMetadata {
    let dm = DataMatrixMetadata {
        has_text: i32::from(record.dm_has_text),
        rows: i32::try_from(record.dm_rows).expect("invalid DM rows"),
        columns: i32::try_from(record.dm_columns).expect("invalid DM columns"),
        eci: i32::try_from(record.dm_eci).expect("invalid DM ECI"),
        gs1: i32::from(record.dm_gs1),
        corrected_codewords: i32::try_from(record.dm_corrected_codewords).expect("invalid DM corrections"),
        macro_kind: i32::try_from(record.dm_macro).expect("invalid DM macro"),
        sequence_index: i32::try_from(record.dm_sequence_index).expect("invalid DM sequence index"),
        sequence_count: i32::try_from(record.dm_sequence_count).expect("invalid DM sequence count"),
        sequence_file_id: i32::try_from(record.dm_sequence_file_id).expect("invalid DM file ID"),
        reader_programming: i32::from(record.dm_reader_programming),
        fnc1_position: i32::try_from(record.dm_fnc1_position).expect("invalid DM FNC1"),
        application_indicator: i32::try_from(record.dm_application_indicator).expect("invalid DM application indicator"),
    };
    let length = usize::try_from(record.dm_payload_length).expect("negative DM payload length");
    assert!(length <= 4096, "DM payload exceeds ABI capacity");
    if record.symbology != "DATA_MATRIX" {
        assert_eq!(length, 0, "unexpected DM payload");
        assert_eq!(dm, DataMatrixMetadata::ABSENT, "unexpected DM metadata");
    } else {
        let square = dm.rows == dm.columns && [10,12,14,16,18,20,22,24,26,32,36,40,44,48,52,64,72,80,88,96,104,120,132,144].contains(&dm.rows);
        let rectangle = [(8,18),(8,32),(12,26),(12,36),(16,36),(16,48)].contains(&(dm.rows,dm.columns));
        assert!((square || rectangle) && (-1..=999999).contains(&dm.eci)
            && (0..=2178).contains(&dm.corrected_codewords) && [0,5,6].contains(&dm.macro_kind)
            && (0..=2).contains(&dm.fnc1_position) && (dm.gs1 == 1) == (dm.fnc1_position == 1)
            && if dm.fnc1_position == 2 { (66..=91).contains(&dm.application_indicator)
                || (98..=123).contains(&dm.application_indicator) || (130..=229).contains(&dm.application_indicator) }
               else { dm.application_indicator == -1 }, "invalid DM metadata");
        assert!((dm.sequence_count == 0 && dm.sequence_index == -1 && dm.sequence_file_id == -1)
            || ((2..=16).contains(&dm.sequence_count) && (0..dm.sequence_count).contains(&dm.sequence_index)
                && (1..=64516).contains(&dm.sequence_file_id)), "invalid DM structured append");
        assert!(dm.has_text == 1 || record.text.is_empty(), "unavailable DM text is nonempty");
    }
    for index in 0..length { assert!((0..=255).contains(&record.dm_payload[index]), "invalid DM payload byte"); }
    dm
}

/// Copies exactly the validated Data Matrix byte prefix, never the scratch tail.
fn own_dm_info(record: &PortableBarcode) -> Option<DataMatrixInfo> {
    if record.symbology != "DATA_MATRIX" { return None; }
    let dm = dm_metadata(record);
    Some(DataMatrixInfo {
        payload_bytes: (0..record.dm_payload_length as usize).map(|i| record.dm_payload[i] as u8).collect(),
        has_text: dm.has_text != 0, rows: dm.rows, columns: dm.columns, eci: dm.eci,
        gs1: dm.gs1 != 0, corrected_codewords: dm.corrected_codewords, macro_kind: dm.macro_kind,
        sequence_index: dm.sequence_index, sequence_count: dm.sequence_count, sequence_file_id: dm.sequence_file_id,
        reader_programming: dm.reader_programming != 0, fnc1_position: dm.fnc1_position,
        application_indicator: dm.application_indicator,
    })
}

/// Validates PDF417 layout/parity, counted storage, ordered byte-offset ECI controls
/// and Macro segmentation fields before fixed buffers or copied vectors are exposed.
fn validate_pdf417_metadata(record: &PortableBarcode) {
    let stacked = record.symbology == "PDF417";
    let metadata = record.pdf417.as_deref();
    if !stacked {
        assert!(metadata.is_none_or(|p| !p.present && p.payload_len == 0
            && p.eci_control_count == 0 && p.rows == 0 && p.columns == 0
            && p.error_correction_level.is_none() && p.error_correction_codewords == 0
            && p.corrected_codewords == 0 && p.eci.is_none() && !p.has_text
            && !p.reader_initialization && !p.macro_present
            && p.macro_file_id_len == 0 && p.macro_optional_count == 0),
            "unexpected PDF417 metadata");
        return;
    }
    let p = metadata.expect("missing PDF417 metadata");
    assert!(p.present && p.payload_len <= 4096 && p.eci_control_count <= 928
        && p.macro_file_id_len <= 2784 && p.macro_optional_count <= 928,
        "invalid counted PDF417 storage");
    if p.variant == Pdf417Variant::Micro {
        assert!(p.error_correction_level.is_none()
            && pdf417::tables::MICRO_LAYOUTS.iter().any(|layout|
                layout.rows == p.rows && layout.columns == p.columns
                    && layout.parity == p.error_correction_codewords),
            "invalid MicroPDF417 layout");
    } else {
        let level = p.error_correction_level.expect("missing PDF417 correction level");
        let total = u32::from(p.rows) * u32::from(p.columns);
        assert!(matches!(p.variant, Pdf417Variant::Full | Pdf417Variant::Compact)
            && (3..=90).contains(&p.rows) && (1..=30).contains(&p.columns)
            && level <= 8 && p.error_correction_codewords == 2_u16 << level
            && u32::from(p.error_correction_codewords) + 1 < total && total <= 928,
            "invalid PDF417 layout");
    }
    assert!(p.corrected_codewords <= p.error_correction_codewords
        && (p.has_text || record.text.is_empty()), "invalid PDF417 payload evidence");
    let mut offset = 0;
    let mut charset = None;
    for control in &p.eci_controls[..p.eci_control_count] {
        assert!(usize::from(control.offset) >= offset
            && usize::from(control.offset) <= p.payload_len, "invalid PDF417 ECI offset");
        offset = usize::from(control.offset);
        assert!(match control.control {
            927 => control.assignment < 900,
            926 => (900..810900).contains(&control.assignment),
            925 => (810900..811800).contains(&control.assignment),
            _ => false,
        }, "invalid PDF417 ECI control");
        if control.control == 927 { charset = Some(control.assignment); }
        if p.has_text {
            assert!(control.control == 927 && matches!(control.assignment, 3 | 26),
                "unknown PDF417 interpretation claims text");
        }
    }
    assert_eq!(p.eci, charset, "invalid PDF417 last charset");
    if p.macro_present {
        let file_id = &p.macro_file_id[..p.macro_file_id_len];
        assert!(p.macro_segment_index <= 99998 && !file_id.is_empty()
            && file_id.len() % 3 == 0
            && file_id.chunks_exact(3).all(|word| word[0] <= b'8'
                && word.iter().all(u8::is_ascii_digit))
            && p.macro_optional_fields[..p.macro_optional_count].iter().all(|word| *word <= 928),
            "invalid PDF417 Macro metadata");
    } else {
        assert!(p.macro_segment_index == 0 && !p.macro_last_segment
            && p.macro_file_id_len == 0 && p.macro_optional_count == 0,
            "unexpected PDF417 Macro tail");
    }
}

/// Copies validated counted PDF417 prefixes and optional macro storage into independent snapshots.
fn own_pdf417_info(record: &PortableBarcode) -> Option<Pdf417Info> {
    if record.symbology != "PDF417" { return None; }
    let p = record.pdf417.as_deref().expect("missing PDF417 metadata");
    Some(Pdf417Info {
        payload_bytes: p.payload[..p.payload_len].to_vec(),
        has_text: p.has_text, variant: p.variant, rows: p.rows, columns: p.columns,
        error_correction_level: p.error_correction_level,
        error_correction_codewords: p.error_correction_codewords,
        corrected_codewords: p.corrected_codewords, eci: p.eci,
        eci_controls: p.eci_controls[..p.eci_control_count].iter()
            .map(|control| (usize::from(control.offset), control.control, control.assignment)).collect(),
        reader_initialization: p.reader_initialization,
        macro_info: p.macro_present.then(|| Pdf417MacroInfo {
            segment_index: p.macro_segment_index,
            file_id: String::from_utf8(p.macro_file_id[..p.macro_file_id_len].to_vec())
                .expect("invalid PDF417 file ID"),
            last_segment: p.macro_last_segment,
            optional_fields: p.macro_optional_fields[..p.macro_optional_count].to_vec(),
        }),
    })
}

/// Validate only the active counted Aztec prefix before Rust or transport publication.
fn validate_aztec_metadata(record: &PortableBarcode) {
    let active = record.aztec.as_deref().filter(|m| m.mode.is_some());
    if record.symbology != "AZTEC" {
        assert!(active.is_none(), "unexpected Aztec metadata");
        return;
    }
    let m = active.expect("missing Aztec metadata");
    let mode = m.mode.unwrap();
    let payload = m.payload_bytes();
    let id = m.sequence_id_bytes();
    assert!((1..=if mode.compact { 4 } else { 32 }).contains(&mode.layers)
        && mode.data_words != 0 && mode.data_words + 3 <= mode.word_capacity()
        && m.corrections <= mode.word_capacity() - mode.data_words
        && mode.mode_corrections <= if mode.compact { 5 } else { 6 },
        "invalid Aztec layout or correction count");
    assert!(payload.len() + id.len() <= crate::aztec::MAX_BYTES
        && m.eci.len() <= crate::aztec::MAX_ECI
        && (m.has_text || record.text.is_empty()), "invalid Aztec counted payload");
    assert!((m.sequence_count == 0 && m.sequence_index == -1 && id.is_empty())
        || ((2..=26).contains(&m.sequence_count)
            && (0..m.sequence_count as i32).contains(&m.sequence_index)), "invalid Aztec sequence");
    let mut previous = 0;
    for control in &m.eci {
        assert!(control.offset >= previous && control.offset as usize <= payload.len()
            && control.assignment <= 999_999 && (!m.has_text || matches!(control.assignment, 3 | 26)),
            "invalid Aztec ECI transition");
        previous = control.offset;
    }
}

fn own_aztec_info(record: &PortableBarcode) -> Option<AztecInfo> {
    if record.symbology != "AZTEC" { return None; }
    let m = record.aztec.as_deref().expect("missing Aztec metadata");
    let mode = m.mode.expect("missing Aztec mode");
    Some(AztecInfo {
        payload_bytes: m.payload_bytes().to_vec(), has_text: m.has_text,
        compact: mode.compact, layers: mode.layers, data_codewords: mode.data_words,
        corrected_codewords: m.corrections, mode_corrected_codewords: mode.mode_corrections,
        eci_controls: m.eci.iter().map(|control| (control.offset as usize, control.assignment)).collect(),
        gs1: m.gs1, reader_initialization: mode.reader_initialization, sequence_index: m.sequence_index,
        sequence_count: m.sequence_count, sequence_id_bytes: m.sequence_id_bytes().to_vec(),
    })
}

fn validate_maxicode_metadata(record: &PortableBarcode) {
    let active = record.maxicode.as_deref().filter(|m| m.mode != 0);
    if record.symbology != "MAXICODE" {
        assert!(active.is_none(), "unexpected MaxiCode metadata");
        return;
    }
    let m = active.expect("missing MaxiCode metadata");
    assert!((2..=6).contains(&m.mode) && m.primary_corrected <= 10
        && m.secondary_corrected <= if m.mode == 5 { 56 } else { 40 }
        && (m.has_text || record.text.is_empty()), "invalid MaxiCode mode, correction or text flag");
    match (m.mode, m.carrier) {
        (2 | 3, Some(c)) => {
            assert!(c.country.iter().chain(c.service.iter()).all(u8::is_ascii_digit),
                    "invalid MaxiCode country or service");
            assert!(if m.mode == 2 {
                (1..=9).contains(&c.postal_len) && c.postal[..c.postal_len].iter().all(u8::is_ascii_digit)
            } else {
                c.postal_len == 6 && c.postal[..6].iter().all(|b| {
                    b.is_ascii_uppercase() || (b' '..=b':').contains(b) && *b != b'!'
                })
            }, "invalid MaxiCode postcode");
        }
        (4..=6, None) => {}
        _ => panic!("invalid MaxiCode carrier presence"),
    }
    let payload = &m.payload;
    assert!((payload.sequence_index == -1 && payload.sequence_count == 0)
        || ((2..=8).contains(&payload.sequence_count)
            && (0..payload.sequence_count as i32).contains(&payload.sequence_index)),
        "invalid MaxiCode append part");
    let mut previous = 0;
    for eci in payload.eci() {
        assert!(eci.offset >= previous && (eci.offset as usize) <= payload.bytes().len()
            && eci.assignment <= 999_999 && (!m.has_text || matches!(eci.assignment, 3 | 26)),
            "invalid MaxiCode ECI transition");
        previous = eci.offset;
    }
}

fn own_maxicode_info(record: &PortableBarcode) -> Option<MaxiCodeInfo> {
    if record.symbology != "MAXICODE" { return None; }
    let m = record.maxicode.as_deref().expect("missing MaxiCode metadata");
    let owned = |s: &[u8]| std::str::from_utf8(s).expect("invalid MaxiCode carrier string").to_owned();
    let (postal_code, country_code, service_class) = match m.carrier {
        Some(c) => (Some(owned(&c.postal[..c.postal_len])), Some(owned(&c.country)), Some(owned(&c.service))),
        None => (None, None, None),
    };
    Some(MaxiCodeInfo {
        payload_bytes: m.payload.bytes().to_vec(), has_text: m.has_text, mode: m.mode,
        postal_code, country_code, service_class, primary_corrected_codewords: m.primary_corrected,
        secondary_corrected_codewords: m.secondary_corrected,
        eci_controls: m.payload.eci().iter().map(|e| (e.offset as usize, e.assignment)).collect(),
        sequence_index: m.payload.sequence_index, sequence_count: m.payload.sequence_count,
    })
}

fn validate_data_bar_metadata(record: &PortableBarcode) {
    let active = record.databar.as_deref().filter(|metadata| metadata.header.layout != 0);
    if record.symbology != "GS1_DATABAR" {
        assert!(active.is_none(), "unexpected DataBar metadata");
        return;
    }
    let metadata = active.expect("missing DataBar metadata");
    assert!(databar::metadata::validate(metadata.header, record.text.as_bytes(),
        metadata.spans(), metadata.payload()).is_some(), "invalid DataBar metadata");
}

fn own_data_bar_info(record: &PortableBarcode) -> Option<DataBarInfo> {
    (record.symbology == "GS1_DATABAR").then(|| {
        record.databar.as_deref().expect("missing DataBar record")
            .snapshot()
    })
}

fn validate_dotcode_metadata(record: &PortableBarcode) {
    let active = record.dotcode.as_deref().filter(|metadata| metadata.rows != 0);
    if record.symbology != "DOTCODE" {
        assert!(active.is_none(), "unexpected DotCode metadata");
        return;
    }
    let info = active.expect("missing DotCode record");
    assert_eq!(info.rows % 2, 1, "noncanonical DotCode fold");
    let data = dotcode::data_words(info.rows, info.columns).expect("invalid DotCode dimensions");
    let payload = &info.payload;
    assert!(info.mask <= 3 && usize::from(info.corrected_codewords) <= 3 + data / 2
        && (info.has_text || record.text.is_empty()), "invalid DotCode mask, correction or text flag");
    match (payload.sequence_index, payload.sequence_count) {
        (None, None) => {}
        (Some(index), Some(count)) if (2..=35).contains(&count) && (1..=count).contains(&index) => {}
        _ => panic!("invalid DotCode append part"),
    }
    assert!(payload.macro_format.is_none_or(|digits| digits.iter().all(u8::is_ascii_digit)),
        "invalid DotCode macro format");
    let mut previous = 0;
    for eci in payload.eci() {
        assert!(eci.offset >= previous && usize::from(eci.offset) <= payload.bytes().len()
            && eci.assignment <= dotcode::MAX_ECI_ASSIGNMENT, "invalid DotCode ECI");
        previous = eci.offset;
    }
}

fn own_dotcode_info(record: &PortableBarcode) -> Option<DotCodeInfo> {
    (record.symbology == "DOTCODE").then(|| {
        let info = record.dotcode.as_deref().expect("missing DotCode record");
        let payload = &info.payload;
        DotCodeInfo {
            payload_bytes: payload.bytes().to_vec(), has_text: info.has_text,
            rows: info.rows, columns: info.columns, mask: info.mask,
            corrected_codewords: info.corrected_codewords, gs1: payload.gs1,
            reader_programming: payload.reader_programming, macro_format: payload.macro_format,
            eci_controls: payload.eci().iter().map(|e| (usize::from(e.offset), e.assignment)).collect(),
            sequence_index: payload.sequence_index, sequence_count: payload.sequence_count,
        }
    })
}

fn validate_han_xin_metadata(record: &PortableBarcode) {
    let active = record.han_xin.as_deref().and_then(|info| info.symbol.map(|symbol| (info, symbol)));
    if record.symbology != "HAN_XIN" {
        assert!(active.is_none(), "unexpected Han Xin metadata");
        return;
    }
    let (info, symbol) = active.expect("missing Han Xin metadata");
    let parity = hanxin::check_words(symbol.version, symbol.level).expect("invalid Han Xin layout");
    let payload = &info.payload;
    assert!(symbol.mask <= 3 && usize::from(info.corrected_codewords) <= parity
        && (info.has_text || record.text.is_empty()) && (!payload.gs1() || payload.eci().is_empty()),
        "invalid Han Xin mask, correction, text or GS1 controls");
    let mut previous = 0;
    for eci in payload.eci() {
        assert!(eci.offset >= previous && usize::from(eci.offset) <= payload.bytes().len()
            && eci.assignment <= 999_999, "invalid Han Xin ECI");
        previous = eci.offset;
    }
}

fn own_han_xin_info(record: &PortableBarcode) -> Option<HanXinInfo> {
    let record = record.han_xin.as_deref()?;
    let symbol = record.symbol?;
    Some(HanXinInfo {
        payload_bytes: record.payload.bytes().to_vec(), has_text: record.has_text,
        version: symbol.version, level: symbol.level, mask: symbol.mask,
        corrected_codewords: record.corrected_codewords, gs1: record.payload.gs1(),
        eci_controls: record.payload.eci().iter().map(|e| (usize::from(e.offset), e.assignment)).collect(),
    })
}

/// Rejects absent/foreign retail metadata and inappropriate counted text together.
fn ean_upc_metadata(record: &PortableBarcode) -> Option<EanUpcInfo> {
    if record.symbology != "EAN_UPC" {
        assert!(record.ean_upc_info.is_none(), "unexpected retail metadata");
        return None;
    }
    let info = record.ean_upc_info.expect("missing retail metadata");
    assert!(info.valid_bytes(record.text.as_bytes()), "invalid counted retail digits");
    Some(info)
}

/// Applies geometry, payload and format-specific metadata invariants as one publication gate.
fn validate_barcode(record: &PortableBarcode, width: u32, height: u32) {
    validate_text(&record.text, &record.symbology);
    validate_bounds(record.left, record.top, record.right, record.bottom, width, height);
    validate_corners(&record.corners);
    assert!(if matches!(record.symbology.as_str(), "QR_CODE" | "DATA_MATRIX" | "PDF417"
        | "AZTEC" | "MAXICODE" | "DOTCODE" | "HAN_XIN") { record.votes == 1 && record.scanlines == 0 }
        else { 2 <= record.votes && record.votes <= record.scanlines && record.scanlines <= 21 },
        "generated vote metadata is invalid");
    qr_metadata(record);
    dm_metadata(record);
    validate_pdf417_metadata(record);
    validate_aztec_metadata(record);
    validate_maxicode_metadata(record);
    validate_data_bar_metadata(record);
    validate_dotcode_metadata(record);
    validate_han_xin_metadata(record);
    ean_upc_metadata(record);
    match record.itf_info {
        Some(info) => assert!(record.symbology == "ITF" && info.valid_bytes(record.text.as_bytes()),
                              "invalid counted ITF digits or family"),
        None => assert_ne!(record.symbology, "ITF", "missing ITF metadata"),
    }
    assert!(record.fit_error.is_finite() && record.fit_error >= 0.0,
        "generated fit error is invalid");
}

/// Copies each validated pooled record into independent Rust storage while its borrow is live.
fn own_barcodes(records: &RecordPool, decoder: &RegionDecoderKernel, count: usize, width: u32, height: u32) -> Vec<Barcode> {
    let mut barcodes = Vec::with_capacity(count);
    for index in 0..count {
        let record = decoder.slots.get(records, index as i64);
        let record = record.borrow();
        validate_barcode(&record, width, height);
        barcodes.push(Barcode {
            text: record.text.clone(),
            symbology: record.symbology.clone(),
            left: record.left as u32,
            top: record.top as u32,
            right: record.right as u32,
            bottom: record.bottom as u32,
            corners: std::array::from_fn(|i| record.corners[i]),
            votes: record.votes as u32,
            scanlines: record.scanlines as u32,
            fit_error: record.fit_error,
            qr_info: own_qr_info(&record),
            data_matrix_info: own_dm_info(&record),
            pdf417_info: own_pdf417_info(&record),
            aztec_info: own_aztec_info(&record),
            maxicode_info: own_maxicode_info(&record),
            data_bar_info: own_data_bar_info(&record),
            dotcode_info: own_dotcode_info(&record),
            han_xin_info: own_han_xin_info(&record),
            ean_upc_info: record.ean_upc_info,
            itf_info: record.itf_info,
        });
    }
    barcodes
}


#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct QRMetadata {
/// QR symbol version (1–40); zero in absent C metadata.
    pub version: i32,
/// QR correction level encoded L=0, M=1, Q=2, H=3; -1 when absent.
    pub level: i32,
/// QR data-mask index 0–7; -1 when absent.
    pub mask: i32,
/// Number of codewords corrected by error correction, not a confidence score.
    pub corrected_codewords: i32,
/// QR FNC1 mode indicator; zero means no FNC1 mode.
    pub fnc1: i32,
/// Application indicator; -1 when absent.
    pub application_indicator: i32,
/// Structured-append segment index; -1 when absent.
    pub sequence_index: i32,
/// Structured-append segment count; zero when absent.
    pub sequence_count: i32,
/// QR structured-append parity byte; -1 when absent.
    pub sequence_parity: i32,
    /// Exact physical subtype; zero in absent metadata.
    pub subtype: i32,
}

impl QRMetadata {
    /// Non-QR slot metadata: unknown version/level/mask and absent sequence controls.
    pub const ABSENT: Self = Self { version: 0, level: -1, mask: -1,
        corrected_codewords: 0, fnc1: 0, application_indicator: -1,
        sequence_index: -1, sequence_count: 0, sequence_parity: -1, subtype: 0 };
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct DataMatrixMetadata {
/// Whether the decoded payload has a supported text representation.
    pub has_text: i32,
/// Symbol height in modules/rows, excluding quiet zone; zero in absent C metadata.
    pub rows: i32,
/// Symbol width in modules/data columns, excluding quiet zone; zero in absent C metadata.
    pub columns: i32,
/// Extended Channel Interpretation assignment; absent as None in Rust or -1 in C.
    pub eci: i32,
/// Whether the Data Matrix payload uses GS1 interpretation.
    pub gs1: i32,
/// Number of codewords corrected by error correction, not a confidence score.
    pub corrected_codewords: i32,
/// Data Matrix macro marker; zero means absent.
    pub macro_kind: i32,
/// Structured-append segment index; -1 when absent.
    pub sequence_index: i32,
/// Structured-append segment count; zero when absent.
    pub sequence_count: i32,
/// Structured-append file identifier; -1 when absent.
    pub sequence_file_id: i32,
/// Whether the Data Matrix reader-programming control is present.
    pub reader_programming: i32,
/// Data Matrix FNC1 position metadata; zero when absent.
    pub fnc1_position: i32,
/// Application indicator; -1 when absent.
    pub application_indicator: i32,
}

impl DataMatrixMetadata {
    /// Non-Data-Matrix slot metadata; zero dimensions are absence, not a decoded body.
    pub const ABSENT: Self = Self { has_text: 0, rows: 0, columns: 0, eci: -1, gs1: 0,
        corrected_codewords: 0, macro_kind: 0, sequence_index: -1, sequence_count: 0,
        sequence_file_id: -1, reader_programming: 0, fnc1_position: 0, application_indicator: -1 };
}


#[cfg(test)]
mod entry_clock_tests {
    use super::*;

    #[test]
    #[cfg(not(target_arch = "wasm32"))]
    fn native_try_constructors_report_both_limits_without_invalidating_peers() {
        let mut scanner = Scanner::try_new().unwrap();
        let mut decoder = RegionDecoder::try_new().unwrap();
        let available = scanner.execution_info().available_cpus;
        let options = ExecutionOptions { max_participants: available + 1 };
        for error in [
            Scanner::try_with_execution_options(options).err(),
            RegionDecoder::try_with_execution_options(options).err(),
        ] {
            assert!(matches!(error, Some(InitError::InvalidExecutionOptions {
                requested, available: actual,
            }) if requested == options.max_participants && actual == available));
        }
        let frame = GrayFrame::packed(&[255], 1, 1).unwrap();
        let result = scanner.scan_frame(frame, ScanOptions { budget_ms: 1, ..Default::default() }).unwrap();
        assert!(result.barcodes.is_empty() && !result.complete);
        assert_eq!(result.stop_reason, LocalizationStop::Deadline);
        assert!(decoder.decode_quads_frame(frame, &[], DecodeOptions::default()).unwrap().complete);
    }

    #[test]
    fn raw_and_checked_inputs_keep_operation_specific_validation_order() {
        let mut scanner = Scanner::new();
        let scan = ScanOptions { max_regions: 0, ..Default::default() };
        let find = LocalizationOptions { max_regions: 0, ..Default::default() };
        assert_eq!(scanner.scan_gray(&[], 0, 0, 0, scan), Err(ScanError::InvalidDecodingOptions));
        assert_eq!(scanner.find_regions_gray(&[], 0, 0, 0, find), Err(ScanError::InvalidDimensions));
        let frame = GrayFrame::packed(&[255], 1, 1).unwrap();
        assert_eq!(scanner.scan_frame(frame, scan), Err(ScanError::InvalidDecodingOptions));
        assert_eq!(scanner.find_regions_frame(frame, find), Err(ScanError::InvalidLocalizationOptions));

        let mut decoder = RegionDecoder::new();
        let invalid = Region { left: 0, top: 0, right: 1, bottom: 1, corners: [0.; 8] };
        let expired = DecodeOptions { budget_ms: 1, ..Default::default() };
        assert_eq!(decoder.decode_regions_gray(&[], 1, 1, 1, std::slice::from_ref(&invalid), expired),
            Err(ScanError::BufferTooSmall));
        assert_eq!(decoder.decode_regions_frame(frame, &[invalid], expired), Err(ScanError::InvalidDecodingRegion));
        let result = decoder.decode_regions_frame(frame, &[], expired).unwrap();
        assert_eq!(result.stop_reason, LocalizationStop::Deadline);
        assert_eq!(result.localization_ms, 0.);
    }

    #[test]
    fn consumed_entry_expires_both_scanner_operations_before_inference() {
        let mut scanner = Scanner::new();
        let pixels = [255];
        let started = perf_counter() - 2.0;
        let decoded = scanner.scan_gray_from_entry(&pixels, 1, 1, 1,
            ScanOptions { budget_ms: 1000, max_regions: 32, symbologies: None }, started).unwrap();
        assert!(decoded.barcodes.is_empty());
        assert!(!decoded.complete);
        assert_eq!(decoded.stop_reason, LocalizationStop::Deadline);
        assert!(decoded.elapsed_ms >= 2000.0);
        let localized = scanner.find_regions_gray_from_entry(&pixels, 1, 1, 1,
            LocalizationOptions { budget_ms: 1000, max_regions: 32, symbologies: None }, started).unwrap();
        assert!(localized.regions.is_empty());
        assert!(!localized.complete);
        assert_eq!(localized.stop_reason, LocalizationStop::Deadline);
        assert!(localized.elapsed_ms >= 2000.0);
        // Consumed time does not skip validation or change error precedence.
        assert_eq!(scanner.scan_gray_from_entry(&[], 0, 0, 0,
            ScanOptions { budget_ms: 1001, max_regions: 32, symbologies: None }, started),
            Err(ScanError::InvalidDimensions));
        assert_eq!(scanner.find_regions_gray_from_entry(&[], 0, 0, 0,
            LocalizationOptions { budget_ms: 1001, max_regions: 32, symbologies: None }, started),
            Err(ScanError::InvalidDimensions));
    }

    #[test]
    fn queued_entry_time_is_total_elapsed_not_localization_work() {
        let mut scanner = Scanner::with_execution_options(
            ExecutionOptions { max_participants: 1 }).unwrap();
        let original_entry = perf_counter() - 1.0;
        let call_started = perf_counter();
        let result = scanner.scan_gray_from_entry(&[255], 1, 1, 1,
            ScanOptions { budget_ms: 5000, max_regions: 32,
                symbologies: Some(SymbologySet::EMPTY.with(Symbology::EanUpc).into()) },
            original_entry).unwrap();
        let call_elapsed_ms = (perf_counter() - call_started) * 1000.0;
        assert!(result.elapsed_ms >= 1000.0);
        assert!(result.localization_ms <= call_elapsed_ms + 1.0,
            "localization included time before actual image processing");
    }

    #[test]
    fn consumed_supplied_entry_validates_regions_and_allows_unlimited_reuse() {
        let mut decoder = RegionDecoder::new();
        let pixels = [255];
        let started = perf_counter() - 2.0;
        let expired = decoder.decode_regions_gray_from_entry(
            &pixels, 1, 1, 1, &[], DecodeOptions { budget_ms: 1000, symbologies: None }, started).unwrap();
        assert!(!expired.complete);
        assert_eq!(expired.stop_reason, LocalizationStop::Deadline);
        assert!(expired.elapsed_ms >= 2000.0);
        assert_eq!(expired.localization_ms, 0.0);
        let invalid = Region {
            left: 0, top: 0, right: 1, bottom: 1, corners: [0.0; 8],
        };
        assert_eq!(decoder.decode_regions_gray_from_entry(
            &pixels, 1, 1, 1, &[invalid], DecodeOptions { budget_ms: 1000, symbologies: None }, started),
            Err(ScanError::InvalidDecodingRegion));
        // Zero remains unlimited even with a fully consumed finite-call entry.
        let unlimited = decoder.decode_regions_gray_from_entry(
            &pixels, 1, 1, 1, &[], DecodeOptions::default(), started).unwrap();
        assert!(unlimited.complete);
        assert_eq!(unlimited.stop_reason, LocalizationStop::Complete);
        assert!(unlimited.barcodes.is_empty());
        assert_eq!(unlimited.localization_ms, 0.0);
        assert!(unlimited.elapsed_ms >= 2000.0);
        let one_ms = decoder.decode_regions_gray_from_entry(
            &pixels, 1, 1, 1, &[], DecodeOptions { budget_ms: 1, symbologies: None }, perf_counter()).unwrap();
        assert_eq!(one_ms.stop_reason, LocalizationStop::Deadline);
        assert!(decoder.decode_regions_gray(&pixels, 1, 1, 1, &[], DecodeOptions::default()).unwrap().complete);
    }

    #[test]
    fn owned_conversion_finalization_uses_original_entry_and_inclusive_deadline() {
        let started = 10.0;
        assert_eq!(finish_timing(started, 10.0625, 125, LocalizationStop::Complete),
            (62.5, LocalizationStop::Complete));
        assert_eq!(finish_timing(started, 10.125, 125, LocalizationStop::Complete),
            (125.0, LocalizationStop::Deadline));
        assert_eq!(finish_timing(started, 10.25, 0, LocalizationStop::Complete),
            (250.0, LocalizationStop::Complete));
        assert_eq!(finish_timing(started, 10.0625, 125, LocalizationStop::RegionLimit),
            (62.5, LocalizationStop::RegionLimit));
        assert_eq!(finish_timing(started, 10.25, 125, LocalizationStop::RegionLimit),
            (250.0, LocalizationStop::Deadline));
        assert_eq!(decoding_deadline(started, 125), started + 0.122);
        assert_eq!(localization_deadline(started, 125), started + 0.124);
        assert_eq!(decoding_deadline(started, 1), started);
        assert_eq!(localization_deadline(started, 1), started);
    }

    #[test]
    fn large_native_budgets_and_execution_limits_are_not_narrowed() {
        let available = ExecutionOwner::available_participants();
        let max = Scanner::with_execution_options(ExecutionOptions { max_participants: available }).unwrap();
        assert_eq!(max.execution_info().participant_limit, available);
        drop(max);
        assert!(matches!(Scanner::with_execution_options(
            ExecutionOptions { max_participants: available + 1 }), Err(ScanError::InvalidExecutionOptions)));
        assert!(matches!(RegionDecoder::with_execution_options(
            ExecutionOptions { max_participants: available + 1 }), Err(ScanError::InvalidExecutionOptions)));
        let mut scanner = Scanner::with_execution_options(ExecutionOptions { max_participants: 1 }).unwrap();
        let mut decoder = RegionDecoder::with_execution_options(ExecutionOptions { max_participants: 1 }).unwrap();
        for budget_ms in [1001, u32::MAX as u64 + 1, u64::MAX] {
            let scan = scanner.scan_gray(&[255], 1, 1, 1,
                ScanOptions { budget_ms, symbologies: Some(SymbologySet::EMPTY.into()), ..ScanOptions::default() }).unwrap();
            assert!(scan.complete && scan.barcodes.is_empty());
            assert_eq!(scan.execution.participants_used, 0);
            let localization = scanner.find_regions_gray(&[255], 1, 1, 1,
                LocalizationOptions { budget_ms, symbologies: Some(SymbologySet::EMPTY.into()), ..LocalizationOptions::default() }).unwrap();
            assert!(localization.complete && localization.regions.is_empty());
            let supplied = decoder.decode_regions_gray(&[255], 1, 1, 1, &[],
                DecodeOptions { budget_ms, symbologies: None }).unwrap();
            assert!(supplied.complete && supplied.barcodes.is_empty());
            assert_eq!(supplied.localization_ms, 0.);
        }
        assert!(decoding_deadline(perf_counter(), u64::MAX).is_finite());
        assert_eq!(decoding_deadline(perf_counter(), 0), f64::INFINITY);
    }

    #[test]
    fn empty_requests_validate_geometry_and_keep_consumed_finite_deadlines() {
        let mut decoder = RegionDecoder::with_execution_options(ExecutionOptions { max_participants: 1 }).unwrap();
        let invalid = Region { left: 0, top: 0, right: 1, bottom: 1, corners: [0.; 8] };
        let options = DecodeOptions { budget_ms: 1, symbologies: Some(SymbologySet::EMPTY.into()) };
        assert_eq!(decoder.decode_regions_gray(&[255], 1, 1, 1, &[invalid], options),
            Err(ScanError::InvalidDecodingRegion));
        let result = decoder.decode_regions_gray_from_entry(&[255], 1, 1, 1, &[], options,
            perf_counter() - 1.).unwrap();
        assert!(!result.complete && result.barcodes.is_empty());
        assert_eq!(result.stop_reason, LocalizationStop::Deadline);
        assert_eq!(result.execution.participants_used, 0);
        assert_eq!(result.execution.peak_participants, 0);
        assert!(decoder.decode_regions_gray(&[255], 1, 1, 1, &[], DecodeOptions::default()).unwrap().complete);
    }
}

#[cfg(test)]
mod regression_tests;
