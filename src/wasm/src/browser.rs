// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Low-level wasm-bindgen transport beneath the ESM/worker API.
//!
//! Each owner reuses one Wasm allocation for uploaded grayscale pixels. Returned
//! JS arrays/metadata own their storage, never views into scanner scratch. The
//! facade captures entry time in common-origin seconds before upload/validation;
//! conversion/finalization uses that same timestamp and millisecond budget.
//! Every owner exposes the same thirteen families.
use barry::{Barcode, DecodeOptions, DecodingResult, ExecutionInfo, ExecutionOptions, LocalizationOptions, LocalizationResult, Region, ScanError, ScanOptions, SymbologySelection, SymbologySet};
use js_sys::{Array, Object, Reflect, Uint8Array};
use wasm_bindgen::prelude::*;

/// Construct the JavaScript exception returned through wasm-bindgen's Result ABI.
fn error(message: &str) -> JsValue { js_sys::Error::new(message).into() }
fn invalid_argument(message: &str) -> JsValue {
    let exception = error(message);
    match Reflect::set(&exception, &"barryCode".into(), &"INVALID_ARGUMENT".into()) {
        Ok(_) => exception,
        Err(cause) => cause,
    }
}
/// Preserve the core's actionable validation/ownership error as a JS exception.
fn scan_error(value: ScanError) -> JsValue { invalid_argument(&value.to_string()) }

/// Install the common nonnegative epoch-millisecond origin before any calls.
/// Repeating the identical origin succeeds; a changed/invalid origin fails.
#[wasm_bindgen(js_name = initializeClock)]
pub fn initialize_clock(origin: f64) -> Result<(), JsValue> {
    barry::initialize_browser_clock(origin).map_err(error)
}

/// Provision the shared persistent pool outside scan clocks in threaded builds.
/// `participants` is an integer1..u32::MAX including the caller; core/browser
/// capacity validation may reject it. Helpers receive the same millisecond origin.
#[cfg(feature = "threads")]
#[wasm_bindgen(js_name = initializeThreadPool)]
pub async fn initialize_thread_pool(origin: f64, participants: f64) -> Result<(), JsValue> {
    if !integer(participants, 1.0, u32::MAX as f64) { return Err(invalid_argument("invalid execution options")); }
    barry::initialize_thread_pool(origin, participants as usize).await
}

/// Drain/close the explicitly provisioned threaded pool; do not free live lanes.
#[cfg(feature = "threads")]
#[wasm_bindgen(js_name = closeThreadPool)]
pub fn close_thread_pool() -> Result<(), JsValue> { barry::close_thread_pool() }

/// Return the module's WebAssembly.Memory, not an independent copy of its bytes.
/// Views must be refreshed after reserve/growth; never retain them after free.
#[wasm_bindgen(js_name = wasmMemory)]
pub fn wasm_memory() -> JsValue { wasm_bindgen::memory() }

/// Return the options contract the ESM facade probes before binding methods.
#[wasm_bindgen(js_name = optionsContractVersion)]
pub fn options_contract_version() -> u32 { barry::OPTIONS_CONTRACT_VERSION }

/// Binding and binary must both support the current low-level selection layout.
/// The generation-specific symbol prevents stale glue from passing this check.
#[wasm_bindgen(js_name = ownerProfileProtocolVersion13)]
pub fn owner_profile_protocol_version_13() -> u32 { 13 }

/// Return the thirteen supported family bits; explicit zero searches nothing.
#[wasm_bindgen(js_name = supportedSymbologies)]
pub fn supported_symbologies() -> u32 { SymbologySet::ALL.bits() }

/// Largest duration integer exactly representable by JavaScript Number.
const MAX_SAFE_INTEGER: f64 = 9_007_199_254_740_991.0;

/// Validate the caller-inclusive allocation (0=Auto) before core construction.
fn execution_options(participants: f64) -> Result<ExecutionOptions, JsValue> {
    if !integer(participants, 0.0, u32::MAX as f64) {
        return Err(invalid_argument("invalid execution options"));
    }
    Ok(ExecutionOptions { max_participants: participants as usize })
}

/// Owner-local reusable upload storage; no reference to the caller's JS buffer.
#[derive(Default)]
struct Input { bytes: Vec<u8>, uploaded: usize }
impl Input {
    /// Reserve at least this many accessible bytes and return its Wasm offset.
    /// Integer0..u32::MAX is accepted. Growth discards obsolete pixels; allocation
    /// failure is a JS error. Any prior typed-array view may be detached/obsolete.
    fn reserve(&mut self, required: f64) -> Result<u32, JsValue> {
        if !integer(required, 0.0, u32::MAX as f64) { return Err(scan_error(ScanError::BufferTooSmall)); }
        let required = required as usize;
        if self.bytes.len() < required {
            // Do not preserve/copy obsolete pixels on growth. No borrowed frame
            // exists outside a synchronous call, so replacement is safe.
            let capacity = required.max(self.bytes.len().saturating_mul(2)).min(u32::MAX as usize);
            drop(std::mem::take(&mut self.bytes));
            let mut replacement = Vec::new();
            replacement.try_reserve_exact(capacity).map_err(|_| error("unable to allocate image buffer"))?;
            replacement.resize(capacity, 0);
            self.bytes = replacement;
        }
        self.uploaded = required;
        Ok(self.bytes.as_mut_ptr() as u32)
    }
}
/// Reject NaN/infinity/fractions before float-to-integer transport conversions.
fn integer(value: f64, min: f64, max: f64) -> bool {
    value.is_finite() && value.fract() == 0.0 && value >= min && value <= max
}
/// Validate positive dimensions, stride and accessible final-row bytes.
/// Bounds are65535 per dimension/100million pixels; final-row padding is unused.
/// `started` is a finite common-origin entry timestamp in seconds, never reset.
fn image(input: &Input, width: f64, height: f64, stride: f64, started: f64) -> Result<(u32, u32, usize), JsValue> {
    if !integer(width, 1.0, 65535.0) || !integer(height, 1.0, 65535.0) || width * height > 100_000_000.0 {
        return Err(scan_error(ScanError::InvalidDimensions));
    }
    if !integer(stride, width, u32::MAX as f64) { return Err(scan_error(ScanError::InvalidStride)); }
    let required = (height as u64 - 1).checked_mul(stride as u64)
        .and_then(|n| n.checked_add(width as u64)).ok_or_else(|| scan_error(ScanError::BufferTooSmall))?;
    // Capacity can belong to a previous, larger frame; only this upload is readable.
    if required > input.uploaded as u64 { return Err(scan_error(ScanError::BufferTooSmall)); }
    if !started.is_finite() { return Err(invalid_argument("invalid entry timestamp")); }
    Ok((width as u32, height as u32, stride as usize))
}
/// Validate JS-safe budget/cap and ten exact selection words before narrowing.
fn options(budget: f64, mask: f64, subtypes: f64, policy: f64,
    itf_subtypes: f64, itf_min_length: f64, itf_max_length: f64,
    qr_subtypes: f64, pdf417_subtypes: f64, databar_subtypes: f64, databar_read_linked_component: f64,
    maximum: f64, localization: bool) -> Result<(u64, u32, SymbologySelection), JsValue> {
    if !integer(budget, 0.0, MAX_SAFE_INTEGER) || !integer(maximum, 1.0, 128.0) {
        return Err(scan_error(if localization { ScanError::InvalidLocalizationOptions } else { ScanError::InvalidDecodingOptions }));
    }
    if ![mask, subtypes, policy, itf_subtypes, qr_subtypes, pdf417_subtypes, databar_subtypes]
        .into_iter().all(|value| integer(value, 0.0, u32::MAX as f64))
        || !integer(itf_min_length, 0.0, i32::MAX as f64)
        || !integer(itf_max_length, -1.0, i32::MAX as f64)
        || !integer(databar_read_linked_component, 0.0, 1.0)
    {
        return Err(invalid_argument("invalid symbology selection"));
    }
    let requested = SymbologySelection::from_words(mask as u32, subtypes as u32, policy as u32,
        itf_subtypes as u32, itf_min_length as i32, itf_max_length as i32,
        qr_subtypes as u32, pdf417_subtypes as u32, databar_subtypes as u32, databar_read_linked_component as u32)
        .ok_or_else(|| invalid_argument("invalid symbology selection"))?;
    Ok((budget as u64, maximum as u32, requested))
}
/// Set one result property, propagating a JavaScript reflection exception.
fn set(object: &Object, name: &str, value: impl Into<JsValue>) -> Result<(), JsValue> {
    Reflect::set(object, &JsValue::from_str(name), &value.into()).map(|_| ())
}
/// Copy unclipped canonical corners and clipped exclusive integer bounds to JS.
fn bounds(object: &Object, left: u32, top: u32, right: u32, bottom: u32, corners: &[f64; 8]) -> Result<(), JsValue> {
    set(object, "left", left)?; set(object, "top", top)?;
    set(object, "right", right)?; set(object, "bottom", bottom)?;
    let values = Array::new_with_length(8);
    for (i, value) in corners.iter().enumerate() { values.set(i as u32, JsValue::from_f64(*value)); }
    set(object, "corners", values)
}
/// Snapshot accepted geometry, exact payload bytes and all optional control metadata.
/// Null metadata means absent, not an invented default; payloadBytes is a copy.
fn barcode(value: &Barcode) -> Result<JsValue, JsValue> {
    let object = Object::new();
    bounds(&object, value.left, value.top, value.right, value.bottom, &value.corners)?;
    set(&object, "text", value.text.as_str())?;
    set(&object, "symbology", value.symbology.as_str())?;
    set(&object, "votes", value.votes)?; set(&object, "scanlines", value.scanlines)?;
    set(&object, "fitError", value.fit_error)?;
    let qr = if let Some(info) = &value.qr_info {
        let out = Object::new();
        set(&out, "version", info.version)?; set(&out, "errorCorrection", info.error_correction)?;
        set(&out, "mask", info.mask)?; set(&out, "correctedCodewords", info.corrected_codewords)?;
        set(&out, "fnc1", info.fnc1)?; set(&out, "applicationIndicator", info.application_indicator)?;
        set(&out, "sequenceIndex", info.sequence_index)?; set(&out, "sequenceCount", info.sequence_count)?;
        set(&out, "sequenceParity", info.sequence_parity)?;
        set(&out, "subtype", match info.subtype {
            barry::QrSubtype::Model1 => "MODEL_1",
            barry::QrSubtype::Model2 => "MODEL_2",
            barry::QrSubtype::MicroQr => "MICRO_QR",
        })?;
        JsValue::from(out)
    } else { JsValue::NULL };
    set(&object, "qrInfo", qr)?;
    let dm = if let Some(info) = &value.data_matrix_info {
        let out = Object::new();
        // This copies into a new JS allocation, never a view into Wasm scratch.
        set(&out, "payloadBytes", Uint8Array::from(info.payload_bytes.as_slice()))?;
        set(&out, "hasText", info.has_text)?; set(&out, "rows", info.rows)?;
        set(&out, "columns", info.columns)?; set(&out, "eci", info.eci)?; set(&out, "gs1", info.gs1)?;
        set(&out, "correctedCodewords", info.corrected_codewords)?; set(&out, "macroKind", info.macro_kind)?;
        set(&out, "sequenceIndex", info.sequence_index)?; set(&out, "sequenceCount", info.sequence_count)?;
        set(&out, "sequenceFileId", info.sequence_file_id)?; set(&out, "readerProgramming", info.reader_programming)?;
        set(&out, "fnc1Position", info.fnc1_position)?; set(&out, "applicationIndicator", info.application_indicator)?;
        JsValue::from(out)
    } else { JsValue::NULL };
    set(&object, "dataMatrixInfo", dm)?;
    let pdf = if let Some(info) = &value.pdf417_info {
        let out = Object::new();
        set(&out, "payloadBytes", Uint8Array::from(info.payload_bytes.as_slice()))?;
        set(&out, "hasText", info.has_text)?;
        set(&out, "variant", match info.variant {
            barry::Pdf417Variant::Full => "full",
            barry::Pdf417Variant::Compact => "compact",
            barry::Pdf417Variant::Micro => "micro",
        })?;
        set(&out, "rows", u32::from(info.rows))?; set(&out, "columns", u32::from(info.columns))?;
        set(&out, "errorCorrectionLevel", info.error_correction_level
            .map_or(JsValue::NULL, |v| JsValue::from_f64(f64::from(v))))?;
        set(&out, "errorCorrectionCodewords", u32::from(info.error_correction_codewords))?;
        set(&out, "correctedCodewords", u32::from(info.corrected_codewords))?;
        set(&out, "eci", info.eci.map_or(JsValue::NULL, |v| JsValue::from_f64(f64::from(v))))?;
        let controls = Array::new_with_length(info.eci_controls.len() as u32);
        for (index, &(offset, control, assignment)) in info.eci_controls.iter().enumerate() {
            let item = Object::new();
            set(&item, "offset", offset as u32)?; set(&item, "control", u32::from(control))?;
            set(&item, "assignment", assignment)?;
            controls.set(index as u32, item.into());
        }
        set(&out, "eciControls", controls)?;
        set(&out, "readerInitialization", info.reader_initialization)?;
        let macro_info = if let Some(info) = &info.macro_info {
            let item = Object::new();
            set(&item, "segmentIndex", info.segment_index)?; set(&item, "fileId", info.file_id.as_str())?;
            set(&item, "lastSegment", info.last_segment)?;
            let optional = Array::new_with_length(info.optional_fields.len() as u32);
            for (index, &word) in info.optional_fields.iter().enumerate() {
                optional.set(index as u32, JsValue::from_f64(f64::from(word)));
            }
            set(&item, "optionalFields", optional)?;
            JsValue::from(item)
        } else { JsValue::NULL };
        set(&out, "macroInfo", macro_info)?;
        JsValue::from(out)
    } else { JsValue::NULL };
    set(&object, "pdf417Info", pdf)?;
    let aztec = if let Some(info) = &value.aztec_info {
        let out = Object::new();
        set(&out, "payloadBytes", Uint8Array::from(info.payload_bytes.as_slice()))?;
        set(&out, "hasText", info.has_text)?;
        set(&out, "compact", info.compact)?;
        set(&out, "layers", u32::from(info.layers))?;
        set(&out, "dataCodewords", u32::from(info.data_codewords))?;
        set(&out, "correctedCodewords", u32::from(info.corrected_codewords))?;
        set(&out, "modeCorrectedCodewords", u32::from(info.mode_corrected_codewords))?;
        let controls = Array::new_with_length(info.eci_controls.len() as u32);
        for (index, &(offset, assignment)) in info.eci_controls.iter().enumerate() {
            let item = Object::new();
            set(&item, "offset", offset as u32)?;
            set(&item, "assignment", assignment)?;
            controls.set(index as u32, item.into());
        }
        set(&out, "eciControls", controls)?;
        set(&out, "gs1", info.gs1)?;
        set(&out, "readerInitialization", info.reader_initialization)?;
        set(&out, "sequenceIndex", info.sequence_index)?;
        set(&out, "sequenceCount", info.sequence_count)?;
        set(&out, "sequenceIdBytes", Uint8Array::from(info.sequence_id_bytes.as_slice()))?;
        JsValue::from(out)
    } else { JsValue::NULL };
    set(&object, "aztecInfo", aztec)?;
    let maxi = if let Some(info) = &value.maxicode_info {
        let out = Object::new();
        set(&out, "payloadBytes", Uint8Array::from(info.payload_bytes.as_slice()))?;
        set(&out, "hasText", info.has_text)?;
        set(&out, "mode", u32::from(info.mode))?;
        for (name, field) in [
            ("postalCode", info.postal_code.as_deref()),
            ("countryCode", info.country_code.as_deref()),
            ("serviceClass", info.service_class.as_deref()),
        ] {
            set(&out, name, field.map_or(JsValue::NULL, JsValue::from_str))?;
        }
        set(&out, "primaryCorrectedCodewords", u32::from(info.primary_corrected_codewords))?;
        set(&out, "secondaryCorrectedCodewords", u32::from(info.secondary_corrected_codewords))?;
        let controls = Array::new_with_length(info.eci_controls.len() as u32);
        for (index, &(offset, assignment)) in info.eci_controls.iter().enumerate() {
            let item = Object::new();
            set(&item, "offset", offset as u32)?;
            set(&item, "assignment", assignment)?;
            controls.set(index as u32, item.into());
        }
        set(&out, "eciControls", controls)?;
        set(&out, "sequenceIndex", info.sequence_index)?;
        set(&out, "sequenceCount", info.sequence_count)?;
        JsValue::from(out)
    } else { JsValue::NULL };
    set(&object, "maxicodeInfo", maxi)?;
    let databar = if let Some(info) = &value.data_bar_info {
        let out = Object::new();
        set(&out, "layout", match info.layout {
            barry::DataBarLayout::OmnidirectionalOrTruncated => "OMNIDIRECTIONAL_OR_TRUNCATED",
            barry::DataBarLayout::Stacked => "STACKED",
            barry::DataBarLayout::StackedOmnidirectional => "STACKED_OMNIDIRECTIONAL",
            barry::DataBarLayout::Limited => "LIMITED",
            barry::DataBarLayout::Expanded => "EXPANDED",
            barry::DataBarLayout::ExpandedStacked => "EXPANDED_STACKED",
            barry::DataBarLayout::StackedUnspecified => "STACKED_UNSPECIFIED",
        })?;
        set(&out, "dataRows", u32::from(info.data_rows))?;
        set(&out, "linkage", match info.linkage {
            barry::DataBarLinkage::Standalone => "STANDALONE",
            barry::DataBarLinkage::LinkedUnread => "LINKED_UNREAD",
            barry::DataBarLinkage::CcA => "CC_A",
            barry::DataBarLinkage::CcB => "CC_B",
        })?;
        set(&out, "primaryLength", info.primary_length as u32)?;
        set(&out, "secondaryOffset", info.secondary_offset
            .map_or(JsValue::NULL, |offset| JsValue::from_f64(offset as f64)))?;
        // Ordinary arrays own their bytes and can be frozen (unlike Uint8Array).
        let packets = Array::new_with_length(info.extra_packets.len() as u32);
        for (index, packet) in info.extra_packets.iter().enumerate() {
            let item = Object::new();
            set(&item, "identifier", packet.identifier)?;
            let bytes = Array::new_with_length(packet.bytes.len() as u32);
            for (offset, &byte) in packet.bytes.iter().enumerate() {
                bytes.set(offset as u32, JsValue::from_f64(f64::from(byte)));
            }
            set(&item, "bytes", bytes)?;
            packets.set(index as u32, item.into());
        }
        set(&out, "extraPackets", packets)?;
        JsValue::from(out)
    } else { JsValue::NULL };
    set(&object, "dataBarInfo", databar)?;
    let dotcode = if let Some(info) = &value.dotcode_info {
        let out = Object::new();
        set(&out, "payloadBytes", Uint8Array::from(info.payload_bytes.as_slice()))?;
        set(&out, "hasText", info.has_text)?;
        set(&out, "rows", u32::from(info.rows))?;
        set(&out, "columns", u32::from(info.columns))?;
        set(&out, "mask", u32::from(info.mask))?;
        set(&out, "correctedCodewords", u32::from(info.corrected_codewords))?;
        set(&out, "gs1", info.gs1)?;
        set(&out, "readerProgramming", info.reader_programming)?;
        let macro_format = if let Some(digits) = &info.macro_format {
            JsValue::from_str(std::str::from_utf8(digits).map_err(|_| error("invalid DotCode macro format"))?)
        } else { JsValue::NULL };
        set(&out, "macroFormat", macro_format)?;
        let controls = Array::new_with_length(info.eci_controls.len() as u32);
        for (index, &(offset, assignment)) in info.eci_controls.iter().enumerate() {
            let item = Object::new();
            set(&item, "offset", offset as u32)?;
            set(&item, "assignment", assignment)?;
            controls.set(index as u32, item.into());
        }
        set(&out, "eciControls", controls)?;
        set(&out, "sequenceIndex", info.sequence_index.map_or(JsValue::NULL, |n| JsValue::from_f64(f64::from(n))))?;
        set(&out, "sequenceCount", info.sequence_count.map_or(JsValue::NULL, |n| JsValue::from_f64(f64::from(n))))?;
        JsValue::from(out)
    } else { JsValue::NULL };
    set(&object, "dotcodeInfo", dotcode)?;
    let retail = if let Some(info) = &value.ean_upc_info {
        let out = Object::new();
        set(&out, "subtype", info.subtype.as_str())?;
        set(&out, "supplement", value.ean_upc_supplement().map_or(JsValue::NULL, JsValue::from_str))?;
        JsValue::from(out)
    } else { JsValue::NULL };
    set(&object, "eanUpcInfo", retail)?;
    let itf = if let Some(info) = &value.itf_info {
        let out = Object::new();
        set(&out, "subtype", info.subtype.as_str())?;
        JsValue::from(out)
    } else { JsValue::NULL };
    set(&object, "itfInfo", itf)?;
    let han_xin = if let Some(info) = &value.han_xin_info {
        let out = Object::new();
        set(&out, "payloadBytes", Uint8Array::from(info.payload_bytes.as_slice()))?;
        set(&out, "hasText", info.has_text)?;
        set(&out, "version", u32::from(info.version))?;
        set(&out, "level", u32::from(info.level))?;
        set(&out, "mask", u32::from(info.mask))?;
        set(&out, "correctedCodewords", u32::from(info.corrected_codewords))?;
        set(&out, "gs1", info.gs1)?;
        let controls = Array::new_with_length(info.eci_controls.len() as u32);
        for (index, &(offset, assignment)) in info.eci_controls.iter().enumerate() {
            let item = Object::new();
            set(&item, "offset", offset as u32)?;
            set(&item, "assignment", assignment)?;
            controls.set(index as u32, item.into());
        }
        set(&out, "eciControls", controls)?;
        JsValue::from(out)
    } else { JsValue::NULL };
    set(&object, "hanXinInfo", han_xin)?;
    Ok(object.into())
}
/// Publish actual milliseconds and complete/partial stop state without clamping.
fn timing(object: &Object, complete: bool, stop: barry::LocalizationStop, elapsed: f64) -> Result<(), JsValue> {
    set(object, "complete", complete)?; set(object, "stopReason", stop as u32)?;
    set(object, "elapsedMs", elapsed)
}
/// Snapshot caller-inclusive allocation and observed participant counters.
fn execution(value: ExecutionInfo) -> Result<JsValue, JsValue> {
    let object = Object::new();
    set(&object, "availableCpus", value.available_cpus as u32)?;
    set(&object, "participantLimit", value.participant_limit as u32)?;
    set(&object, "poolHelpers", value.pool_helpers as u32)?;
    set(&object, "participantsUsed", value.participants_used as u32)?;
    set(&object, "peakParticipants", value.peak_participants as u32)?;
    Ok(object.into())
}
/// Own all result arrays first, then finalize within the original call deadline.
/// Finished partial barcodes survive; JS conversion cannot restart the budget.
fn decoding(mut result: DecodingResult, started: f64, budget: u64) -> Result<JsValue, JsValue> {
    let object = Object::new();
    let values = Array::new_with_length(result.barcodes.len() as u32);
    for (i, value) in result.barcodes.iter().enumerate() { values.set(i as u32, barcode(value)?); }
    set(&object, "barcodes", values)?;
    set(&object, "localizationMs", result.localization_ms)?;
    set(&object, "execution", execution(result.execution)?)?;
    result.finish_at(started, budget);
    timing(&object, result.complete, result.stop_reason, result.elapsed_ms)?;
    Ok(object.into())
}
/// Own geometry-only results and include conversion in the original clock.
fn localization(mut result: LocalizationResult, started: f64, budget: u64) -> Result<JsValue, JsValue> {
    let object = Object::new();
    let values = Array::new_with_length(result.regions.len() as u32);
    for (i, value) in result.regions.iter().enumerate() {
        let out = Object::new();
        bounds(&out, value.left, value.top, value.right, value.bottom, &value.corners)?;
        values.set(i as u32, out.into());
    }
    set(&object, "regions", values)?;
    set(&object, "execution", execution(result.execution)?)?;
    result.finish_at(started, budget);
    timing(&object, result.complete, result.stop_reason, result.elapsed_ms)?;
    Ok(object.into())
}
/// Validate at most128 supplied finite eight-number quadrilaterals, including[].
/// The core independently validates winding/convexity/start and derives bounds;
/// caller object identity and any payload/reference fields are not inference.
fn regions(value: &JsValue) -> Result<Vec<Region>, JsValue> {
    if !Array::is_array(value) { return Err(scan_error(ScanError::InvalidDecodingRegion)); }
    let values: &Array = value.unchecked_ref();
    if values.length() > 128 { return Err(scan_error(ScanError::TooManyDecodingRegions)); }
    let mut output = Vec::with_capacity(values.length() as usize);
    for value in values.iter() {
        if value.is_null() || !value.is_object() { return Err(scan_error(ScanError::InvalidDecodingRegion)); }
        let points = Reflect::get(&value, &JsValue::from_str("corners"))?;
        if !Array::is_array(&points) { return Err(scan_error(ScanError::InvalidDecodingRegion)); }
        let points: &Array = points.unchecked_ref();
        if points.length() != 8 { return Err(scan_error(ScanError::InvalidDecodingRegion)); }
        let mut corners = [0.0; 8];
        for (index, slot) in corners.iter_mut().enumerate() {
            *slot = points.get(index as u32).as_f64().filter(|n| n.is_finite())
                .ok_or_else(|| scan_error(ScanError::InvalidDecodingRegion))?;
        }
        // Convexity, winding and canonical start are revalidated by the core.
        output.push(Region { left: 0, top: 0, right: 0, bottom: 0, corners });
    }
    Ok(output)
}

/// Thread-confined scanner plus reusable input; use the ESM facade for lifecycle.
/// Generated free drops the owner/input after synchronous calls drain. Results
/// already returned to JS remain independent and valid across reuse and close.
#[wasm_bindgen]
pub struct WasmScanner { scanner: barry::Scanner, input: Input }
#[wasm_bindgen]
impl WasmScanner {
    /// Construct outside call clocks;0 participants requests core Auto allocation.
    /// Invalid/noninteger/out-of-capacity allocations return a JS exception.
    #[wasm_bindgen(constructor)]
    pub fn new(participants: f64) -> Result<Self, JsValue> {
        Ok(Self { scanner: barry::Scanner::with_execution_options(execution_options(participants)?).map_err(scan_error)?, input: Input::default() })
    }
    /// Reserve upload bytes, returning an offset valid until growth or owner free.
    /// Refresh memory views after this call;0 is permitted, allocation may fail.
    #[wasm_bindgen(js_name = reserveInput)]
    pub fn reserve_input(&mut self, required: f64) -> Result<u32, JsValue> { self.input.reserve(required) }
    /// Accessible upload capacity in bytes; not an image length or total workspace.
    #[wasm_bindgen(getter, js_name = inputCapacity)]
    pub fn input_capacity(&self) -> u32 { self.input.bytes.len() as u32 }
    /// Scan uploaded pixels with native ownership and one original entry clock.
    /// Dimensions/stride obey `image`; budget0=Unlimited, cap1..128, mask0=empty.
    /// `started` is common-origin seconds captured before facade preparation.
    /// Returns copied payload/geometry/metadata and real partial/elapsed state;
    /// validation/core/JS conversion failures throw, never select another reader.
    #[wasm_bindgen(js_name = scanGray)]
    pub fn scan_gray(&mut self, width: f64, height: f64, stride: f64, budget: f64, mask: f64, subtypes: f64, policy: f64,
        itf_subtypes: f64, itf_min_length: f64, itf_max_length: f64,
        qr_subtypes: f64, pdf417_subtypes: f64, databar_subtypes: f64, databar_read_linked_component: f64,
        maximum: f64, started: f64) -> Result<JsValue, JsValue> {
        let (budget_ms, max_regions, symbologies) = options(budget, mask, subtypes, policy,
            itf_subtypes, itf_min_length, itf_max_length, qr_subtypes, pdf417_subtypes, databar_subtypes,
            databar_read_linked_component, maximum, false)?;
        let (width, height, stride) = image(&self.input, width, height, stride, started)?;
        decoding(self.scanner.scan_gray_at(&self.input.bytes, width, height, stride,
            ScanOptions { budget_ms, max_regions, symbologies: Some(symbologies) }, started).map_err(scan_error)?, started, budget_ms)
    }
    /// Localize uploaded pixels without treating unread geometry as decoded data.
    /// Uses the same dimensions/options/common-origin timestamp as scanGray;
    /// returns copied regions and actual completion/stop/time/allocation fields.
    #[wasm_bindgen(js_name = findRegionsGray)]
    pub fn find_regions_gray(&mut self, width: f64, height: f64, stride: f64, budget: f64, mask: f64, subtypes: f64, policy: f64,
        itf_subtypes: f64, itf_min_length: f64, itf_max_length: f64,
        qr_subtypes: f64, pdf417_subtypes: f64, databar_subtypes: f64, databar_read_linked_component: f64,
        maximum: f64, started: f64) -> Result<JsValue, JsValue> {
        let (budget_ms, max_regions, symbologies) = options(budget, mask, subtypes, policy,
            itf_subtypes, itf_min_length, itf_max_length, qr_subtypes, pdf417_subtypes, databar_subtypes,
            databar_read_linked_component, maximum, true)?;
        let (width, height, stride) = image(&self.input, width, height, stride, started)?;
        localization(self.scanner.find_regions_gray_at(&self.input.bytes, width, height, stride,
            LocalizationOptions { budget_ms, max_regions, symbologies: Some(symbologies) }, started).map_err(scan_error)?, started, budget_ms)
    }
}

/// Standalone supplied-region owner: no CNN graph is constructed or invoked.
/// Input reuse/free rules match WasmScanner; each returned payload is copied into JS storage.
#[wasm_bindgen]
pub struct WasmRegionDecoder { decoder: barry::RegionDecoder, input: Input }
#[wasm_bindgen]
impl WasmRegionDecoder {
    /// Construct a decode owner outside clocks;0=Auto caller-inclusive allocation.
    #[wasm_bindgen(constructor)]
    pub fn new(participants: f64) -> Result<Self, JsValue> {
        Ok(Self { decoder: barry::RegionDecoder::with_execution_options(execution_options(participants)?).map_err(scan_error)?, input: Input::default() })
    }
    /// Reserve reusable upload bytes; returned offset/views expire on growth/free.
    #[wasm_bindgen(js_name = reserveInput)]
    pub fn reserve_input(&mut self, required: f64) -> Result<u32, JsValue> { self.input.reserve(required) }
    /// Current accessible upload capacity in bytes, not retained result storage.
    #[wasm_bindgen(getter, js_name = inputCapacity)]
    pub fn input_capacity(&self) -> u32 { self.input.bytes.len() as u32 }
    /// Decode0..128 supplied quads against the uploaded original grayscale pixels.
    /// Budget0=Unlimited, mask0=empty; started is original common-origin seconds.
    /// No CNN runs and localization time is zero. Validation/decoding/conversion
    /// share the entry clock; output bytes/geometry survive owner reuse/free.
    #[wasm_bindgen(js_name = decodeRegionsGray)]
    pub fn decode_regions_gray(&mut self, width: f64, height: f64, stride: f64, budget: f64, mask: f64, subtypes: f64, policy: f64,
        itf_subtypes: f64, itf_min_length: f64, itf_max_length: f64,
        qr_subtypes: f64, pdf417_subtypes: f64, databar_subtypes: f64, databar_read_linked_component: f64,
        supplied: JsValue, started: f64) -> Result<JsValue, JsValue> {
        let (budget_ms, _, symbologies) = options(budget, mask, subtypes, policy,
            itf_subtypes, itf_min_length, itf_max_length, qr_subtypes, pdf417_subtypes, databar_subtypes,
            databar_read_linked_component, 128.0, false)?;
        let (width, height, stride) = image(&self.input, width, height, stride, started)?;
        let supplied = regions(&supplied)?;
        decoding(self.decoder.decode_regions_gray_at(&self.input.bytes, width, height, stride,
            &supplied, DecodeOptions { budget_ms, symbologies: Some(symbologies) }, started).map_err(scan_error)?, started, budget_ms)
    }
}
