// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Pool-retained decode records, reused rather than transferred to callers.
//!
//! Geometry is in original-image pixels. Family metadata has explicit absent
//! sentinels; text is not a substitute for binary payload storage. Copying a
//! record preserves copied data and clears the old binary tail on shorter reuse.
// One-time import of authenticated adapted Rust; recognition arithmetic preserved.
use crate::algorithm::*;

/// Observed QR body layout copied with canonical corners and warp.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub(crate) struct QrSourceIdentity {
    pub(crate) version: i64,
    pub(crate) size: i64,
    pub(crate) subtype: i64,
}

impl QrSourceIdentity {
    pub(crate) const EMPTY: Self = Self { version: 0, size: 0, subtype: 0 };

    pub(crate) fn valid(self) -> bool {
        match u8::try_from(self.subtype).ok().and_then(crate::QrSubtype::from_id) {
            Some(crate::QrSubtype::Model1) => (1..=14).contains(&self.version) && self.size == 17 + 4 * self.version,
            Some(crate::QrSubtype::Model2) => (1..=40).contains(&self.version) && self.size == 17 + 4 * self.version,
            Some(crate::QrSubtype::MicroQr) => (1..=4).contains(&self.version) && self.size == 9 + 2 * self.version,
            None => false,
        }
    }

    /// Micro QR has a planar fit, even when stored in the shared warp bank.
    pub(crate) fn association_warp_offset(self, stored_offset: i64) -> i64 {
        if self.subtype == crate::QrSubtype::MicroQr as i64 { -1 } else { stored_offset }
    }
}

impl PortableBarcode {
    pub(crate) fn qr_identity(&self) -> QrSourceIdentity {
        QrSourceIdentity { version: self.qr_version, size: self.qr_size, subtype: self.qr_subtype }
    }
}

/// Mutable internal decode result with preallocated geometry and byte scratch.
///
/// Only the counted prefix of the decoder's slot range is live. Fields for a
/// different symbology may be defaults or stale scratch and must not be read as
/// metadata for that result. Public snapshots are copied out before reuse.
#[derive(Debug)]
pub struct PortableBarcode {
    /// Retained decoded text when the selected family provides a text interpretation.
    pub text: String,
    /// Canonical format name used to select the applicable metadata below.
    pub symbology: String,
    /// Left axis-aligned image bound in pixels; zero in a new record.
    pub left: i64,
    /// Top axis-aligned image bound in pixels; zero in a new record.
    pub top: i64,
    /// Right axis-aligned image bound in pixels; zero in a new record.
    pub right: i64,
    /// Bottom axis-aligned image bound in pixels; zero in a new record.
    pub bottom: i64,
    /// Four ordered `(x, y)` image-pixel corners, stored as eight doubles.
    pub corners: crate::buffers::F64Buffer,
    /// QR's 98-double warp model; meaningful only for a QR result.
    pub qr_warp: crate::buffers::F64Buffer,
    /// Decoder's supporting vote count, not a calibrated probability.
    pub votes: i64,
    /// Number of attempted sampled scanlines for a linear result, not just supporting votes.
    pub scanlines: i64,
    /// Decoder fit residual; zero by default, not a universal confidence scale.
    pub fit_error: f64,
    /// QR version code from the decoder; zero before a QR result is stored.
    pub qr_version: i64,
    /// QR correction-level code; `-1` when absent.
    pub qr_level: i64,
    /// QR mask index; `-1` when absent.
    pub qr_mask: i64,
    /// Number of QR codewords corrected for this accepted result.
    pub qr_corrected_codewords: i64,
    /// QR FNC1 mode code; zero when no FNC1 mode is present.
    pub qr_fnc1: i64,
    /// QR application indicator; `-1` when absent.
    pub qr_application_indicator: i64,
    /// QR structured-append sequence index; `-1` when absent.
    pub qr_sequence_index: i64,
    /// QR structured-append symbol count; zero when absent.
    pub qr_sequence_count: i64,
    /// QR structured-append parity byte value; `-1` when absent.
    pub qr_sequence_parity: i64,
    /// Physical QR subtype ID; zero for non-QR records.
    pub qr_subtype: i64,
    /// Observed module side for same-body source association; zero otherwise.
    pub(crate) qr_size: i64,
    /// Fixed 4096-element byte-value storage, using integers for decoder scratch.
    pub dm_payload: crate::buffers::I64Buffer,
    /// Live byte count in `dm_payload`, from zero through its fixed capacity.
    pub dm_payload_length: i64,
    /// Whether the Data Matrix payload has an accepted text interpretation.
    pub dm_has_text: bool,
    /// Data Matrix symbol height in modules; zero when absent.
    pub dm_rows: i64,
    /// Data Matrix symbol width in modules; zero when absent.
    pub dm_columns: i64,
    /// Data Matrix ECI assignment; `-1` when absent.
    pub dm_eci: i64,
    /// Whether Data Matrix GS1 semantics were decoded.
    pub dm_gs1: bool,
    /// Number of Data Matrix codewords corrected for this result.
    pub dm_corrected_codewords: i64,
    /// Data Matrix macro code; zero when absent.
    pub dm_macro: i64,
    /// Data Matrix structured-append sequence index; `-1` when absent.
    pub dm_sequence_index: i64,
    /// Data Matrix structured-append symbol count; zero when absent.
    pub dm_sequence_count: i64,
    /// Data Matrix structured-append file identifier; `-1` when absent.
    pub dm_sequence_file_id: i64,
    /// Whether Data Matrix reader-programming metadata is present.
    pub dm_reader_programming: bool,
    /// Data Matrix FNC1 position metadata; zero in the cleared state.
    pub dm_fnc1_position: i64,
    /// Data Matrix application indicator; `-1` when absent.
    pub dm_application_indicator: i64,
    /// Constructor-enabled PDF417 storage; absent for owners without that family.
    pub(crate) pdf417: Option<Box<crate::pdf417::Pdf417Record>>,
    /// Constructor-enabled counted Aztec storage; absent for owners without that family.
    pub(crate) aztec: Option<Box<crate::aztec::Record>>,
    /// Constructor-enabled MaxiCode storage for the staggered matrix family.
    pub(crate) maxicode: Option<Box<crate::maxicode::Record>>,
    /// Constructor-enabled packed DataBar link and packet storage.
    pub(crate) databar: Option<Box<crate::databar::metadata::Record>>,
    /// Counted DotCode data and controls, allocated once for a decoding slot.
    pub(crate) dotcode: Option<Box<crate::dotcode::Record>>,
    /// Counted Han Xin data and controls, allocated outside measured decoding.
    pub(crate) han_xin: Option<Box<crate::hanxin::Record>>,
    /// Compact physical retail type and suffix length; text retains all digits.
    pub(crate) ean_upc_info: Option<crate::EanUpcInfo>,
    /// Compact physical ITF subtype; text owns every decoded digit.
    pub(crate) itf_info: Option<crate::ItfInfo>,
}

impl PortableBarcode {
    /// Allocate PDF417 metadata and text capacity once, before scanning.
    /// Reinitialization panics rather than replacing live storage.
    pub(crate) fn enable_pdf417(&mut self) {
        assert!(self.pdf417.is_none(), "PDF417 storage initialized twice");
        self.pdf417 = Some(Box::new(crate::pdf417::Pdf417Record::new()));
        self.text.reserve(8192);
        self.symbology.reserve(16);
    }

    /// Clear the optional PDF417 record without changing its allocation.
    pub(crate) fn clear_pdf417(&mut self) {
        if let Some(metadata) = self.pdf417.as_deref_mut() { metadata.clear(); }
    }

    /// Allocate counted Aztec metadata once before any image work.
    pub(crate) fn enable_aztec(&mut self) {
        assert!(self.aztec.is_none(), "Aztec storage initialized twice");
        self.aztec = Some(Box::new(crate::aztec::Record::new()));
        self.text.reserve(8192);
        self.symbology.reserve(16);
    }

    /// Reset live metadata while preserving the allocation.
    pub(crate) fn clear_aztec(&mut self) {
        if let Some(metadata) = self.aztec.as_deref_mut() { metadata.clear(); }
    }

    /// Reserve counted storage and maximum Latin-1 UTF-8 projection before work.
    pub(crate) fn enable_maxicode(&mut self) {
        assert!(self.maxicode.is_none(), "MaxiCode storage initialized twice");
        self.maxicode = Some(Box::new(crate::maxicode::Record::new()));
        self.text.reserve(2 * crate::maxicode::MAX_BYTES);
        self.symbology.reserve(16);
    }

    pub(crate) fn clear_maxicode(&mut self) {
        if let Some(metadata) = self.maxicode.as_deref_mut() { metadata.clear(); }
    }

    pub(crate) fn enable_databar(&mut self) {
        assert!(self.databar.is_none(), "DataBar storage initialized twice");
        self.databar = Some(Box::new(crate::databar::metadata::Record::new()));
        self.text.reserve(crate::databar::metadata::MAX_TEXT_BYTES);
        self.symbology.reserve(16);
    }

    pub(crate) fn clear_databar(&mut self) {
        if let Some(metadata) = self.databar.as_deref_mut() { metadata.clear(); }
    }

    pub(crate) fn enable_dotcode(&mut self) {
        assert!(self.dotcode.is_none(), "DotCode storage initialized twice");
        self.dotcode = Some(Box::new(crate::dotcode::Record::new()));
        self.text.reserve(crate::dotcode::MAX_TEXT_BYTES);
        self.symbology.reserve(16);
    }

    pub(crate) fn clear_dotcode(&mut self) {
        if let Some(metadata) = self.dotcode.as_deref_mut() { metadata.clear(); }
    }

    pub(crate) fn enable_han_xin(&mut self) {
        assert!(self.han_xin.is_none(), "Han Xin storage initialized twice");
        self.han_xin = Some(Box::new(crate::hanxin::Record::new()));
        self.text.reserve(crate::hanxin::MAX_TEXT_BYTES);
        self.symbology.reserve(16);
    }

    pub(crate) fn clear_han_xin(&mut self) {
        if let Some(metadata) = self.han_xin.as_deref_mut() { metadata.clear(); }
    }

    /// Construct an empty record with eight corners, a 98-double QR warp, and
    /// 4096 byte-value slots. Optional stacked and matrix metadata is enabled separately.
    pub fn new() -> Self {
        let mut __field_text = String::new();
        let mut __field_symbology = String::new();
        let mut __field_left = 0;
        let mut __field_top = 0;
        let mut __field_right = 0;
        let mut __field_bottom = 0;
        let mut __field_corners: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_qr_warp: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_votes = 0;
        let mut __field_scanlines = 0;
        let mut __field_fit_error = 0.0;
        let mut __field_qr_version = 0;
        let mut __field_qr_level = 0;
        let mut __field_qr_mask = 0;
        let mut __field_qr_corrected_codewords = 0;
        let mut __field_qr_fnc1 = 0;
        let mut __field_qr_application_indicator = 0;
        let mut __field_qr_sequence_index = 0;
        let mut __field_qr_sequence_count = 0;
        let mut __field_qr_sequence_parity = 0;
        let mut __field_dm_payload: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_dm_payload_length = 0;
        let mut __field_dm_has_text = false;
        let mut __field_dm_rows = 0;
        let mut __field_dm_columns = 0;
        let mut __field_dm_eci = 0;
        let mut __field_dm_gs1 = false;
        let mut __field_dm_corrected_codewords = 0;
        let mut __field_dm_macro = 0;
        let mut __field_dm_sequence_index = 0;
        let mut __field_dm_sequence_count = 0;
        let mut __field_dm_sequence_file_id = 0;
        let mut __field_dm_reader_programming = false;
        let mut __field_dm_fnc1_position = 0;
        let mut __field_dm_application_indicator = 0;
        '__ctor_34: {
            __field_text = "".to_string();
            __field_symbology = "".to_string();
            __field_left = 0_i64;
            __field_top = 0_i64;
            __field_right = 0_i64;
            __field_bottom = 0_i64;
            __field_corners = crate::buffers::filled_f64(0.0_f64, usize::try_from(8_i64).expect("negative capacity"));
            __field_qr_warp = crate::buffers::filled_f64(0.0_f64, usize::try_from(98_i64).expect("negative capacity"));
            __field_votes = 0_i64;
            __field_scanlines = 0_i64;
            __field_fit_error = 0.0_f64;
            __field_qr_version = 0_i64;
            __field_qr_level = -1_i64;
            __field_qr_mask = -1_i64;
            __field_qr_corrected_codewords = 0_i64;
            __field_qr_fnc1 = 0_i64;
            __field_qr_application_indicator = -1_i64;
            __field_qr_sequence_index = -1_i64;
            __field_qr_sequence_count = 0_i64;
            __field_qr_sequence_parity = -1_i64;
            __field_dm_payload = crate::buffers::filled_i64(0_i64, usize::try_from(4096_i64).expect("negative capacity"));
            __field_dm_payload_length = 0_i64;
            __field_dm_has_text = false;
            __field_dm_rows = 0_i64;
            __field_dm_columns = 0_i64;
            __field_dm_eci = -1_i64;
            __field_dm_gs1 = false;
            __field_dm_corrected_codewords = 0_i64;
            __field_dm_macro = 0_i64;
            __field_dm_sequence_index = -1_i64;
            __field_dm_sequence_count = 0_i64;
            __field_dm_sequence_file_id = -1_i64;
            __field_dm_reader_programming = false;
            __field_dm_fnc1_position = 0_i64;
            __field_dm_application_indicator = -1_i64;
        }
        PortableBarcode {
            text: __field_text,
            symbology: __field_symbology,
            left: __field_left,
            top: __field_top,
            right: __field_right,
            bottom: __field_bottom,
            corners: __field_corners,
            qr_warp: __field_qr_warp,
            votes: __field_votes,
            scanlines: __field_scanlines,
            fit_error: __field_fit_error,
            qr_version: __field_qr_version,
            qr_level: __field_qr_level,
            qr_mask: __field_qr_mask,
            qr_corrected_codewords: __field_qr_corrected_codewords,
            qr_fnc1: __field_qr_fnc1,
            qr_application_indicator: __field_qr_application_indicator,
            qr_sequence_index: __field_qr_sequence_index,
            qr_sequence_count: __field_qr_sequence_count,
            qr_sequence_parity: __field_qr_sequence_parity,
            qr_subtype: 0,
            qr_size: 0,
            dm_payload: __field_dm_payload,
            dm_payload_length: __field_dm_payload_length,
            dm_has_text: __field_dm_has_text,
            dm_rows: __field_dm_rows,
            dm_columns: __field_dm_columns,
            dm_eci: __field_dm_eci,
            dm_gs1: __field_dm_gs1,
            dm_corrected_codewords: __field_dm_corrected_codewords,
            dm_macro: __field_dm_macro,
            dm_sequence_index: __field_dm_sequence_index,
            dm_sequence_count: __field_dm_sequence_count,
            dm_sequence_file_id: __field_dm_sequence_file_id,
            dm_reader_programming: __field_dm_reader_programming,
            dm_fnc1_position: __field_dm_fnc1_position,
            dm_application_indicator: __field_dm_application_indicator,
            pdf417: None,
            aztec: None,
            maxicode: None,
            databar: None,
            dotcode: None,
            han_xin: None,
            ean_upc_info: None,
            itf_info: None,
        }
    }

    /// Erase the previously live byte prefix and restore absent Data Matrix
    /// metadata without resizing storage or clearing unrelated family fields.
    pub fn clear_datamatrix(&mut self) {
        for i in 0_i64..self.dm_payload_length {
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.dm_payload[__barry_index] = __barry_value; };
        }
        { let __barry_value = 0_i64; self.dm_payload_length = __barry_value; };
        { let __barry_value = false; self.dm_has_text = __barry_value; };
        { let __barry_value = 0_i64; self.dm_rows = __barry_value; };
        { let __barry_value = 0_i64; self.dm_columns = __barry_value; };
        { let __barry_value = -1_i64; self.dm_eci = __barry_value; };
        { let __barry_value = false; self.dm_gs1 = __barry_value; };
        { let __barry_value = 0_i64; self.dm_corrected_codewords = __barry_value; };
        { let __barry_value = 0_i64; self.dm_macro = __barry_value; };
        { let __barry_value = -1_i64; self.dm_sequence_index = __barry_value; };
        { let __barry_value = 0_i64; self.dm_sequence_count = __barry_value; };
        { let __barry_value = -1_i64; self.dm_sequence_file_id = __barry_value; };
        { let __barry_value = false; self.dm_reader_programming = __barry_value; };
        { let __barry_value = 0_i64; self.dm_fnc1_position = __barry_value; };
        { let __barry_value = -1_i64; self.dm_application_indicator = __barry_value; };
    }
}

/// Construct the decoder's fixed bank of 128 barcode records in `records`.
pub fn barry_core__pd_slots(records: &mut RecordPool) -> BarcodeSlots { records.barcode_slots(128) }

/// Copy a complete internal result into existing destination storage.
///
/// Self-copy is a no-op. Other calls require nonconflicting `RefCell` borrows.
/// Shorter Data Matrix bytes erase the old live tail; QR warp is copied only
/// for QR. Enabled optional metadata cannot cross into a disabled owner.
pub fn barry_core__pd_copy(target: &RefCell<PortableBarcode>, source: &RefCell<PortableBarcode>) {
    if std::ptr::eq(target, source) { return; }
    target.borrow_mut().text.clone_from(&source.borrow().text);
    target.borrow_mut().symbology.clone_from(&source.borrow().symbology);
    { let __barry_value = source.borrow().left; target.borrow_mut().left = __barry_value; };
    { let __barry_value = source.borrow().top; target.borrow_mut().top = __barry_value; };
    { let __barry_value = source.borrow().right; target.borrow_mut().right = __barry_value; };
    { let __barry_value = source.borrow().bottom; target.borrow_mut().bottom = __barry_value; };
    { let __barry_value = source.borrow().votes; target.borrow_mut().votes = __barry_value; };
    { let __barry_value = source.borrow().scanlines; target.borrow_mut().scanlines = __barry_value; };
    { let __barry_value = source.borrow().fit_error; target.borrow_mut().fit_error = __barry_value; };
    { let __barry_value = source.borrow().qr_version; target.borrow_mut().qr_version = __barry_value; };
    { let __barry_value = source.borrow().qr_level; target.borrow_mut().qr_level = __barry_value; };
    { let __barry_value = source.borrow().qr_mask; target.borrow_mut().qr_mask = __barry_value; };
    { let __barry_value = source.borrow().qr_corrected_codewords; target.borrow_mut().qr_corrected_codewords = __barry_value; };
    { let __barry_value = source.borrow().qr_fnc1; target.borrow_mut().qr_fnc1 = __barry_value; };
    { let __barry_value = source.borrow().qr_application_indicator; target.borrow_mut().qr_application_indicator = __barry_value; };
    { let __barry_value = source.borrow().qr_sequence_index; target.borrow_mut().qr_sequence_index = __barry_value; };
    { let __barry_value = source.borrow().qr_sequence_count; target.borrow_mut().qr_sequence_count = __barry_value; };
    { let __barry_value = source.borrow().qr_sequence_parity; target.borrow_mut().qr_sequence_parity = __barry_value; };
    let (subtype, size) = { let record = source.borrow(); (record.qr_subtype, record.qr_size) };
    {
        let mut record = target.borrow_mut();
        record.qr_subtype = subtype;
        record.qr_size = size;
    }
    let source_dm_payload_length: i64 = source.borrow().dm_payload_length;
    let target_dm_payload_length: i64 = target.borrow().dm_payload_length.clone();
    let _i: i64;
    for i in source_dm_payload_length..target_dm_payload_length {
        { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i); target.borrow_mut().dm_payload[__barry_index] = __barry_value; };
    }
    { let __barry_value = source_dm_payload_length; target.borrow_mut().dm_payload_length = __barry_value; };
    for i in 0_i64..source_dm_payload_length {
        { let __barry_value = to_i64(&(source.borrow().dm_payload[crate::numeric::checked_scratch_index(i)])); let __barry_index = crate::numeric::checked_scratch_index(i); target.borrow_mut().dm_payload[__barry_index] = __barry_value; };
    }
    { let __barry_value = source.borrow().dm_has_text; target.borrow_mut().dm_has_text = __barry_value; };
    { let __barry_value = source.borrow().dm_rows; target.borrow_mut().dm_rows = __barry_value; };
    { let __barry_value = source.borrow().dm_columns; target.borrow_mut().dm_columns = __barry_value; };
    { let __barry_value = source.borrow().dm_eci; target.borrow_mut().dm_eci = __barry_value; };
    { let __barry_value = source.borrow().dm_gs1; target.borrow_mut().dm_gs1 = __barry_value; };
    { let __barry_value = source.borrow().dm_corrected_codewords; target.borrow_mut().dm_corrected_codewords = __barry_value; };
    { let __barry_value = source.borrow().dm_macro; target.borrow_mut().dm_macro = __barry_value; };
    { let __barry_value = source.borrow().dm_sequence_index; target.borrow_mut().dm_sequence_index = __barry_value; };
    { let __barry_value = source.borrow().dm_sequence_count; target.borrow_mut().dm_sequence_count = __barry_value; };
    { let __barry_value = source.borrow().dm_sequence_file_id; target.borrow_mut().dm_sequence_file_id = __barry_value; };
    { let __barry_value = source.borrow().dm_reader_programming; target.borrow_mut().dm_reader_programming = __barry_value; };
    { let __barry_value = source.borrow().dm_fnc1_position; target.borrow_mut().dm_fnc1_position = __barry_value; };
    { let __barry_value = source.borrow().dm_application_indicator; target.borrow_mut().dm_application_indicator = __barry_value; };
    for i in 0_i64..8_i64 {
        { let __barry_value = to_f64(&(source.borrow().corners[crate::numeric::checked_scratch_index(i)])); let __barry_index = crate::numeric::checked_scratch_index(i); target.borrow_mut().corners[__barry_index] = __barry_value; };
    }
    if source.borrow().symbology.clone() == "QR_CODE".to_string() {
        for i in 0_i64..98_i64 {
            { let __barry_value = to_f64(&(source.borrow().qr_warp[crate::numeric::checked_scratch_index(i)])); let __barry_index = crate::numeric::checked_scratch_index(i); target.borrow_mut().qr_warp[__barry_index] = __barry_value; };
        }
    }
    let source = source.borrow();
    let mut target = target.borrow_mut();
    target.ean_upc_info = source.ean_upc_info;
    target.itf_info = source.itf_info;
    match (target.pdf417.as_deref_mut(), source.pdf417.as_deref()) {
        (Some(target), Some(source)) => target.copy_from(source),
        (Some(target), None) => target.clear(),
        (None, Some(source)) => assert!(!source.present, "PDF417 result crossed disabled owner"),
        (None, None) => {}
    }
    match (target.aztec.as_deref_mut(), source.aztec.as_deref()) {
        (Some(target), Some(source)) => target.copy_from(source),
        (Some(target), None) => target.clear(),
        (None, Some(source)) => assert!(source.mode.is_none(), "Aztec result crossed disabled owner"),
        (None, None) => {}
    }
    match (target.maxicode.as_deref_mut(), source.maxicode.as_deref()) {
        (Some(target), Some(source)) => target.copy_from(source),
        (Some(target), None) => target.clear(),
        (None, Some(source)) => assert!(source.mode == 0, "MaxiCode result crossed disabled owner"),
        (None, None) => {}
    }
    match (target.databar.as_deref_mut(), source.databar.as_deref()) {
        (Some(target), Some(source)) => target.copy_from(source),
        (Some(target), None) => target.clear(),
        (None, Some(source)) => assert!(source.header.layout == 0, "DataBar result crossed disabled owner"),
        (None, None) => {}
    }
    match (target.dotcode.as_deref_mut(), source.dotcode.as_deref()) {
        (Some(target), Some(source)) => target.copy_from(source),
        (Some(target), None) => target.clear(),
        (None, Some(source)) => assert!(source.rows == 0, "DotCode result crossed disabled owner"),
        (None, None) => {}
    }
    match (target.han_xin.as_deref_mut(), source.han_xin.as_deref()) {
        (Some(target), Some(source)) => target.copy_from(source),
        (Some(target), None) => target.clear(),
        (None, Some(source)) => assert!(source.symbol.is_none(), "Han Xin result crossed disabled owner"),
        (None, None) => {}
    }
}
