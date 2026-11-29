// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Recognition job records, retained numerical lanes and format admission.
//! Pattern and matrix waves separate admission, execution and publication. Storage
//! is bounded at construction and reused; record slots belong to the supplied pool.
//! All work uses the original deadline, and callers drain waves before mutating
//! borrowed evidence or pixels. Disabled families are not recognized then filtered.

//! Common recognition admission policy. Per-call sets are retained independently
//! of frame resets and deployment capability. Pattern families and matrix
//! alternates are admitted before recognition, not filtered from outputs.
//! Shared guard/digit preparation remains legal for enabled canonical retail
//! hypotheses; matrix half-shares exist only when both families can run.

#[cfg(all(target_arch = "aarch64", not(target_family = "wasm")))]
pub(crate) mod arm64;

#[cfg(not(target_arch = "wasm32"))]
mod native;
#[cfg(not(target_arch = "wasm32"))]
pub(crate) use native::{ExecutionClient, ExecutionOwner, FrameClient, LocalizationScope};

#[cfg(any(test, all(target_arch = "wasm32", not(feature = "wasm-threads"))))]
mod serial;
#[cfg(all(target_arch = "wasm32", not(feature = "wasm-threads")))]
pub(crate) use serial::{ExecutionClient, ExecutionOwner, FrameClient, LocalizationScope};

#[cfg(all(target_arch = "wasm32", feature = "wasm-threads"))]
mod threads;
#[cfg(all(target_arch = "wasm32", feature = "wasm-threads"))]
pub(crate) use threads::{
    ExecutionClient, ExecutionOwner, FrameClient, LocalizationScope, initialize_thread_pool, close_thread_pool,
};

pub(crate) use crate::options::FrameMode;
use crate::options::{EanUpcSubtypeSet, ItfOptions, ItfSubtype, QrSubtypeSet, SymbologySet};
use crate::pipeline::records::QrSourceIdentity;
mod source;
pub(crate) use source::{FrameTask, FrameTaskHandle, FramePriority};

// One-time import of authenticated adapted Rust; recognition arithmetic preserved.
use crate::algorithm::*;

/// A call-scoped image borrow for runtimes that execute matrix jobs at await.
/// Cancellation never needs this transport and must not execute queued jobs.
/// Call-scoped image borrow with pixel dimensions and byte stride.
#[derive(Clone, Copy)]
pub struct MatrixImage<'a> {
    /// Immutable grayscale byte borrow, valid for the MatrixImage lifetime.
    pub pixels: BarryGray<'a>,
    /// Image width in pixels.
    pub width: i64,
    /// Image height in pixels.
    pub height: i64,
    /// Row start spacing in bytes; final-row trailing padding need not be accessible.
    pub stride: i64,
}

/// Reusable internal matrix result; completion, acceptance, text and exact bytes are distinct.
#[derive(Debug)]
pub struct MatrixJobResult {
    /// Whether the operation completed, independently of whether a symbol was accepted.
    pub complete: bool,
    /// Internal stop reason distinguishing completion from deadline/other termination.
    pub stop_code: i64,
    /// Whether structural/payload validation accepted a symbol; incomplete work is not success.
    pub accepted: bool,
    /// Retained UTF-8 text projection; exact binary payload is stored separately where supported.
    pub text: String,
    /// Internal admitted recognition-family tag.
    pub family: i64,
    /// Retained exact Data Matrix bytes stored as i64 values in 0..=255; only the active prefix is payload.
    pub dm_payload: crate::buffers::I64Buffer,
    /// Number of meaningful Data Matrix bytes, bounded by the 4096-element bank.
    pub dm_payload_length: i64,
    /// Whether the Data Matrix payload has a text projection.
    pub dm_has_text: bool,
    /// Decoded Data Matrix row count in modules.
    pub dm_rows: i64,
    /// Decoded Data Matrix column count in modules.
    pub dm_columns: i64,
    /// Data Matrix ECI assignment; -1 when absent.
    pub dm_eci: i64,
    /// Whether Data Matrix GS1/FNC1 interpretation is present.
    pub dm_gs1: bool,
    /// Number of corrected Data Matrix codewords.
    pub dm_corrected_codewords: i64,
    /// Data Matrix macro indicator; zero when absent.
    pub dm_macro: i64,
    /// Data Matrix structured-append index; -1 when absent.
    pub dm_sequence_index: i64,
    /// Data Matrix structured-append count; zero when absent.
    pub dm_sequence_count: i64,
    /// Data Matrix structured-append file identifier; -1 when absent.
    pub dm_sequence_file_id: i64,
    /// Whether reader-programming mode was signaled.
    pub dm_reader_programming: bool,
    /// Data Matrix FNC1 position metadata; zero in the reset state.
    pub dm_fnc1_position: i64,
    /// Data Matrix application indicator; -1 when absent.
    pub dm_application_indicator: i64,
    /// Four fitted image-pixel (x,y) pairs; geometry is not clipped to integer bounds.
    pub corners: crate::buffers::F64Buffer,
    /// Retained 98-element QR warp state copied from the frontend, not borrowed from it.
    pub qr_warp: crate::buffers::F64Buffer,
    /// Geometric fit error; reset to 1e30 before a valid fit is captured.
    pub fit_error: f64,
    /// Decoded QR version; zero before a version is captured.
    pub qr_version: i64,
    /// Observed QR body side in modules; zero before acceptance.
    pub qr_size: i64,
    /// Observed QR model tag; zero before acceptance.
    pub qr_subtype: i64,
    /// QR correction-level tag; -1 when absent.
    pub qr_level: i64,
    /// QR data-mask index; -1 when absent.
    pub qr_mask: i64,
    /// Number of corrected QR codewords.
    pub qr_corrected_codewords: i64,
    /// QR FNC1 mode metadata; zero when absent.
    pub qr_fnc1: i64,
    /// QR application indicator; -1 when absent.
    pub qr_application_indicator: i64,
    /// QR structured-append index; -1 when absent.
    pub qr_sequence_index: i64,
    /// QR structured-append count; zero when absent.
    pub qr_sequence_count: i64,
    /// QR structured-append parity byte; -1 when absent.
    pub qr_sequence_parity: i64,
}

impl MatrixJobResult {
    /// Allocate 4096 payload elements, eight corners and 98 QR warp elements.
    /// Initialize no accepted result: absent ECI/sequence tags use -1 and fit_error uses 1e30.
    pub fn new() -> Self {
        let mut __field_complete = false;
        let mut __field_stop_code = 0;
        let mut __field_accepted = false;
        let mut __field_text = String::new();
        let mut __field_family = 0;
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
        let mut __field_corners: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_qr_warp: crate::buffers::F64Buffer = crate::buffers::empty_f64();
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
        '__ctor_20: {
            __field_complete = false;
            __field_stop_code = 0_i64;
            __field_accepted = false;
            __field_text = "".to_string();
            __field_family = 0_i64;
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
            __field_corners = crate::buffers::filled_f64(0.0_f64, usize::try_from(8_i64).expect("negative capacity"));
            __field_qr_warp = crate::buffers::filled_f64(0.0_f64, usize::try_from(98_i64).expect("negative capacity"));
            __field_fit_error = 1e+30_f64;
            __field_qr_version = 0_i64;
            __field_qr_level = -1_i64;
            __field_qr_mask = -1_i64;
            __field_qr_corrected_codewords = 0_i64;
            __field_qr_fnc1 = 0_i64;
            __field_qr_application_indicator = -1_i64;
            __field_qr_sequence_index = -1_i64;
            __field_qr_sequence_count = 0_i64;
            __field_qr_sequence_parity = -1_i64;
        }
        MatrixJobResult {
            complete: __field_complete,
            stop_code: __field_stop_code,
            accepted: __field_accepted,
            text: __field_text,
            family: __field_family,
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
            corners: __field_corners,
            qr_warp: __field_qr_warp,
            fit_error: __field_fit_error,
            qr_version: __field_qr_version,
            qr_size: 0,
            qr_subtype: 0,
            qr_level: __field_qr_level,
            qr_mask: __field_qr_mask,
            qr_corrected_codewords: __field_qr_corrected_codewords,
            qr_fnc1: __field_qr_fnc1,
            qr_application_indicator: __field_qr_application_indicator,
            qr_sequence_index: __field_qr_sequence_index,
            qr_sequence_count: __field_qr_sequence_count,
            qr_sequence_parity: __field_qr_sequence_parity,
        }
    }

    /// Reset active metadata/results for reuse while retaining allocated scratch capacity.
    pub fn reset(&mut self) {
        { let __barry_value = false; self.complete = __barry_value; };
        { let __barry_value = 0_i64; self.stop_code = __barry_value; };
        { let __barry_value = false; self.accepted = __barry_value; };
        { let __barry_value = "".to_string(); self.text = __barry_value; };
        { let __barry_value = 0_i64; self.family = __barry_value; };
        let _i: i64;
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
        { let __barry_value = 1e+30_f64; self.fit_error = __barry_value; };
        for i in 0_i64..8_i64 {
            { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(i); self.corners[__barry_index] = __barry_value; };
        }
        { let __barry_value = 0_i64; self.qr_version = __barry_value; };
        self.qr_size = 0;
        self.qr_subtype = 0;
        { let __barry_value = -1_i64; self.qr_level = __barry_value; };
        { let __barry_value = -1_i64; self.qr_mask = __barry_value; };
        { let __barry_value = 0_i64; self.qr_corrected_codewords = __barry_value; };
        { let __barry_value = 0_i64; self.qr_fnc1 = __barry_value; };
        { let __barry_value = -1_i64; self.qr_application_indicator = __barry_value; };
        { let __barry_value = -1_i64; self.qr_sequence_index = __barry_value; };
        { let __barry_value = 0_i64; self.qr_sequence_count = __barry_value; };
        { let __barry_value = -1_i64; self.qr_sequence_parity = __barry_value; };
    }

    pub(crate) fn qr_identity(&self) -> QrSourceIdentity {
        QrSourceIdentity { version: self.qr_version, size: self.qr_size, subtype: self.qr_subtype }
    }

    /// Copy completed QR frontend fields into separate reusable result storage, preserving acceptance separately.
    pub fn capture(&mut self, frontend: &QRFrontend, accepted: bool) {
        self.reset();
        self.stop_code = frontend.stop_code;
        self.complete = self.stop_code != 1
            && (frontend.complete || self.stop_code == 2 || self.stop_code == 3);
        if !self.complete || !accepted {
            return;
        }
        self.accepted = true;
        self.text.clone_from(&frontend.text);
        self.fit_error = frontend.fit_error;
        self.corners[..8].copy_from_slice(&frontend.corners[..8]);
        frontend.copy_canonical_warp(&mut self.qr_warp);
        let decoder = &frontend.decoder;
        self.qr_version = decoder.version;
        self.qr_size = frontend.qr_size;
        self.qr_subtype = frontend.qr_subtype;
        assert!(self.qr_identity().valid(), "invalid matrix result QR identity");
        self.qr_level = decoder.level;
        self.qr_mask = decoder.mask;
        self.qr_corrected_codewords = decoder.corrected_codewords;
        self.qr_fnc1 = decoder.fnc1;
        self.qr_application_indicator = decoder.application_indicator;
        self.qr_sequence_index = decoder.sequence_index;
        self.qr_sequence_count = decoder.sequence_count;
        self.qr_sequence_parity = decoder.sequence_parity;
    }

    /// Copy Data Matrix metadata and exact payload bytes into separate reusable storage; text is a separate projection.
    pub fn capture_datamatrix(&mut self, frontend: &DataMatrixFrontend, accepted: bool, text: String) {
        self.reset();
        self.family = 1;
        self.stop_code = frontend.stop_code;
        if self.stop_code == 2 {
            self.stop_code = 3;
        }
        self.complete = self.stop_code != 1
            && (frontend.complete || self.stop_code == 2 || self.stop_code == 3);
        if !self.complete || !accepted {
            return;
        }
        self.accepted = true;
        self.text = text;
        self.fit_error = frontend.fit_error;
        self.corners[..8].copy_from_slice(&frontend.corners[..8]);
        let decoder = &frontend.decoder;
        self.dm_payload_length = decoder.payload_length;
        for i in 0..self.dm_payload_length as usize {
            self.dm_payload[i] = decoder.payload[i];
        }
        self.dm_has_text = decoder.has_text;
        self.dm_rows = decoder.rows;
        self.dm_columns = decoder.columns;
        self.dm_eci = decoder.eci;
        self.dm_gs1 = decoder.gs1;
        self.dm_corrected_codewords = decoder.corrected_codewords;
        self.dm_macro = decoder.py_macro;
        self.dm_sequence_index = decoder.sequence_index;
        self.dm_sequence_count = decoder.sequence_count;
        self.dm_sequence_file_id = decoder.sequence_file_id;
        self.dm_reader_programming = decoder.reader_programming;
        self.dm_fnc1_position = decoder.fnc1_position;
        self.dm_application_indicator = decoder.application_indicator;
    }

    /// Run the selected admitted recognition operation into reusable result storage.
    /// Completion is independent of acceptance; disabled hypotheses do not become postfiltered results.
    pub(crate) fn execute(&mut self, records: &RecordPool, qr: &mut QRFrontend, datamatrix: &mut DataMatrixFrontend, region: &CNNRegion, pixels: BarryGray, width: i64, height: i64, stride: i64, family: i64, deadline: f64, admit_until: f64, requested: SymbologySet) {
        let mut previous_stop = 0;
        self.reset();
        if !requested.has_qr() && !requested.has_datamatrix() {
            self.complete = true;
            return;
        }
        let started = perf_counter();
        let outer_admission = minimum(deadline, admit_until);
        let mut first_admission = outer_admission;
        if requested.has_qr() && requested.has_datamatrix() && outer_admission != f64::INFINITY && started < outer_admission {
            first_admission = started + ((outer_admission - started) / 2.0);
        }
        for attempt in 0..2 {
            let selected = if attempt == 1 { 1 - family } else { family };
            if (selected == 0 && !requested.has_qr()) || (selected == 1 && !requested.has_datamatrix()) { continue; }
            let admission = if attempt == 0 && requested.has_qr() && requested.has_datamatrix() { first_admission } else { outer_admission };
            let now = perf_counter();
            if now >= deadline {
                self.reset();
                self.stop_code = 1;
                return;
            }
            if now >= admission {
                if attempt == 0 {
                    self.reset();
                }
                self.complete = true;
                self.stop_code = if previous_stop == 2 { 2 } else { 3 };
                return;
            }
            if selected == 1 {
                let accepted = if family == 1 && (region.matrix_rows != 0 || region.matrix_columns != 0) {
                    datamatrix.decode_candidate(records, pixels, width, height, stride, &region.corners,
                        region.matrix_rows, region.matrix_columns, region.matrix_polarity,
                        region.matrix_threshold, region.matrix_contrast, region.matrix_error,
                        deadline, admission)
                } else {
                    datamatrix.decode_region(pixels, width, height, stride, &region.corners, deadline, admission)
                };
                let text = if accepted && datamatrix.decoder.has_text {
                    qr.numerics.utf8_text(&datamatrix.decoder.utf8, datamatrix.decoder.utf8_length)
                } else {
                    String::new()
                };
                self.capture_datamatrix(datamatrix, accepted, text);
            } else {
                let accepted = if family == 1 {
                    qr.decode_region(records, pixels, width, height, stride, &region.corners, deadline, admission)
                } else {
                    qr.decode_candidate(records, pixels, width, height, stride, &region.corners,
                        region.matrix_size, region.qr_subtypes, region.matrix_origin, region.matrix_polarity,
                        region.matrix_threshold, region.matrix_contrast, region.matrix_error,
                        deadline, admission)
                };
                self.capture(qr, accepted);
            }
            let finished = perf_counter();
            if self.accepted || !self.complete || finished >= deadline {
                return;
            }
            if self.stop_code == 2 {
                previous_stop = 2;
            } else if previous_stop != 2 && (finished >= admission || self.stop_code == 3) {
                previous_stop = 3;
            }
        }
        if previous_stop != 0 {
            self.stop_code = previous_stop;
        }
    }
}

/// Allocate the fixed 128 matrix result slots in the supplied pool.
pub fn matrix_job_results(records: &mut RecordPool) -> MatrixResultSlots { records.matrix_result_slots(128) }

/// Bounded matrix admission/publication wave with 128 retained job slots.
#[derive(Debug)]
pub struct MatrixJobWave {
    /// Pool-retained region slots used as matrix job inputs.
    pub regions: RegionSlots,
    /// Pool-retained result slots aligned with job indices.
    pub results: MatrixResultSlots,
    /// Per-job lifecycle tags: queued, running, complete, cancelled or deadline.
    pub states: crate::buffers::I64Buffer,
    /// Per-job family tags aligned with result slots.
    pub families: crate::buffers::I64Buffer,
    /// Per-source absolute admission deadlines in the internal seconds clock domain.
    pub admit_until: crate::buffers::F64Buffer,
    /// Retained known-source pixel quadrilaterals, eight elements per entry.
    pub known_corners: crate::buffers::F64Buffer,
    /// Observed QR layouts aligned with known_corners.
    pub(crate) known_identities: Box<[QrSourceIdentity]>,
    /// Retained known-source warp blocks, 98 elements per entry.
    pub known_warps: crate::buffers::F64Buffer,
    /// Active count of known matrix sources, at most 128.
    pub known_count: i64,
    /// Per-call QR subtype admission, independent of temporary linear format selection.
    pub(crate) qr_subtypes: QrSubtypeSet,
    /// Active entry count; retained capacity beyond this prefix is not part of the result.
    pub count: i64,
}

impl MatrixJobWave {
    /// Allocate 128 region/result jobs plus known-source coordinate/identity/warp banks in the pool.
    pub fn new(records: &mut RecordPool) -> Self {
        let __field_regions: RegionSlots;
        let __field_results: MatrixResultSlots;
        let mut __field_states: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_families: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_admit_until: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_known_corners: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_known_warps: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_known_count = 0;
        let mut __field_count = 0;
        '__ctor_21: {
            __field_regions = barry_core__cnn_region_slots(records, 128_i64);
            __field_results = matrix_job_results(records);
            __field_states = crate::buffers::filled_i64(0_i64, usize::try_from(128_i64).expect("negative capacity"));
            __field_families = crate::buffers::filled_i64(0_i64, usize::try_from(128_i64).expect("negative capacity"));
            __field_admit_until = crate::buffers::filled_f64(0.0_f64, usize::try_from(128_i64).expect("negative capacity"));
            __field_known_corners = crate::buffers::filled_f64(0.0_f64, usize::try_from(1024_i64).expect("negative capacity"));
            __field_known_warps = crate::buffers::filled_f64(0.0_f64, usize::try_from(12544_i64).expect("negative capacity"));
            __field_known_count = 0_i64;
            __field_count = 0_i64;
            for i in 0_i64..128_i64 {
                { let __barry_value = 3_i64; let __barry_index = crate::numeric::checked_scratch_index(i); __field_states[__barry_index] = __barry_value; };
                { let __barry_value = f64::INFINITY; let __barry_index = crate::numeric::checked_scratch_index(i); __field_admit_until[__barry_index] = __barry_value; };
            }
        }
        MatrixJobWave {
            regions: __field_regions,
            results: __field_results,
            states: __field_states,
            families: __field_families,
            admit_until: __field_admit_until,
            known_corners: __field_known_corners,
            known_identities: vec![QrSourceIdentity::EMPTY; 128].into_boxed_slice(),
            known_warps: __field_known_warps,
            known_count: __field_known_count,
            qr_subtypes: QrSubtypeSet::ALL,
            count: __field_count,
        }
    }

    fn validate_known_sources(&self) {
        assert!((0..=128).contains(&self.known_count) && self.known_corners.len() == 1024
            && self.known_identities.len() == 128 && self.known_warps.len() == 12544,
            "invalid matrix known-source layout");
        for id in 0..self.known_count as usize {
            assert!(self.known_identities[id].valid(), "invalid matrix known-source QR identity");
            assert!(self.known_corners[id * 8..id * 8 + 8].iter().all(|x| x.is_finite()),
                "nonfinite matrix known-source geometry");
            assert!(self.known_warps[id * 98..id * 98 + 98].iter().all(|x| x.is_finite()),
                "nonfinite matrix known-source warp");
        }
    }

    /// Reset active metadata/results for reuse while retaining allocated scratch capacity.
    pub fn reset(&mut self, records: &RecordPool, count: i64) {
        if (count < 0_i64) || (count > 128_i64) {
            panic!("{}", "invalid matrix wave count".to_string());
        }
        { let __barry_value = count; self.count = __barry_value; };
        { let __barry_value = 0_i64; self.known_count = __barry_value; };
        for i in 0_i64..128_i64 {
            { let __barry_value = 3_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.states[__barry_index] = __barry_value; };
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.families[__barry_index] = __barry_value; };
            { let __barry_value = f64::INFINITY; let __barry_index = crate::numeric::checked_scratch_index(i); self.admit_until[__barry_index] = __barry_value; };
            let region: &RefCell<CNNRegion> = self.regions.get(records, i);
            barry_core__cnn_clear_matrix(region);
            let result: &RefCell<MatrixJobResult> = self.results.get(records, i);
            result.borrow_mut().reset();
        }
    }
}

/// Internal pattern-family tag for EAN/UPC.
pub const FAMILY_EAN_UPC: i64 = 0_i64;

/// Internal pattern-family tag for CODE128.
pub const FAMILY_CODE128: i64 = 1_i64;

/// Internal pattern-family tag for CODE39.
pub const FAMILY_CODE39: i64 = 2_i64;

/// Internal pattern-family tag for CODE93.
pub const FAMILY_CODE93: i64 = 3_i64;

/// Internal pattern-family tag for ITF.
pub const FAMILY_ITF: i64 = 4_i64;

const LEGACY_RUN_LIMIT: i64 = 801;
// 81 printed IATA digits, seven guard runs and two observed quiet runs.
const IATA_RUN_LIMIT: i64 = 819;

fn pattern_family_enabled(family: i64, requested: SymbologySet, itf: ItfOptions) -> bool {
    requested.pattern_family(family) && (family != FAMILY_ITF || !itf.subtypes.is_empty())
}

fn pattern_run_limit(family: i64, requested: SymbologySet, itf: ItfOptions) -> i64 {
    if family == FAMILY_ITF && requested.pattern_family(FAMILY_ITF)
        && itf.subtypes.contains(ItfSubtype::Iata2Of5)
    {
        IATA_RUN_LIMIT
    } else {
        LEGACY_RUN_LIMIT
    }
}

fn has_itf_evidence(rejected: &ItfRejectedSpans) -> bool {
    rejected.ambiguous_grammar || !rejected.as_slice().is_empty()
}

/// Admitted job not yet claimed.
pub const QUEUED: i64 = 0_i64;

/// Job claimed by an execution lane; its borrow is still live.
pub const RUNNING: i64 = 1_i64;

/// Terminal completed job; acceptance is stored separately.
pub const COMPLETE: i64 = 2_i64;

/// Terminal unclaimed job cancelled without recognition.
pub const CANCELLED: i64 = 3_i64;

/// Terminal unfinished job stopped by the original deadline.
pub const DEADLINE: i64 = 4_i64;

/// Reusable threshold/run evidence record borrowed by active pattern waves.
#[derive(Debug)]
pub struct DecodeRunInput {
    /// Threshold evidence scratch for run extraction.
    pub threshold: crate::buffers::F64Buffer,
    /// Forward run-length evidence in profile sample units.
    pub runs: crate::buffers::F64Buffer,
    /// Reversed run-length evidence for alternate reading direction.
    pub reverse_runs: crate::buffers::F64Buffer,
    /// Run edge coordinates in profile sample units.
    pub edges: crate::buffers::F64Buffer,
    /// Active entry count; retained capacity beyond this prefix is not part of the result.
    pub count: i64,
    /// Whether the first active run represents dark intensity.
    pub first_black: bool,
    /// Whether the operation completed, independently of whether a symbol was accepted.
    pub complete: bool,
}

impl DecodeRunInput {
    /// Allocate retained threshold, run, reverse-run and edge banks; initialize empty evidence.
    pub fn new() -> Self {
        let mut __field_threshold: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_runs: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_reverse_runs: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_edges: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_count = 0;
        let mut __field_first_black = false;
        let mut __field_complete = false;
        '__ctor_22: {
            __field_threshold = crate::buffers::filled_f64(0.0_f64, usize::try_from(2048_i64).expect("negative capacity"));
            __field_runs = crate::buffers::filled_f64(0.0, IATA_RUN_LIMIT as usize);
            __field_reverse_runs = crate::buffers::filled_f64(0.0, IATA_RUN_LIMIT as usize);
            __field_edges = crate::buffers::filled_f64(0.0, (IATA_RUN_LIMIT + 1) as usize);
            __field_count = 0_i64;
            __field_first_black = false;
            __field_complete = false;
        }
        DecodeRunInput {
            threshold: __field_threshold,
            runs: __field_runs,
            reverse_runs: __field_reverse_runs,
            edges: __field_edges,
            count: __field_count,
            first_black: __field_first_black,
            complete: __field_complete,
        }
    }

    fn admits_pattern(&self, family: i64, requested: SymbologySet, itf: ItfOptions) -> bool {
        let limit = pattern_run_limit(family, requested, itf);
        assert!(self.runs.len() >= limit as usize && self.reverse_runs.len() >= limit as usize,
            "short pattern run buffer");
        let minimum = if family == FAMILY_ITF { 19 } else { 25 };
        self.complete && (minimum..=limit).contains(&self.count)
    }
}

/// Reusable internal linear pattern result, independent of borrowed profile storage.
#[derive(Debug)]
pub struct DecodeRunResult {
    /// Whether the operation completed, independently of whether a symbol was accepted.
    pub complete: bool,
    /// Whether structural/payload validation accepted a symbol; incomplete work is not success.
    pub accepted: bool,
    /// This accepted retail run sequence used bright bars on a dark field.
    pub inverted: bool,
    /// Retained UTF-8 text projection; exact binary payload is stored separately where supported.
    pub text: String,
    /// Retained canonical symbology label; empty in a reset/unaccepted result.
    pub symbology: String,
    /// First run index associated with the accepted reading.
    pub start_run: i64,
    /// Terminal run-boundary metadata from the accepted reading.
    pub end_run: i64,
    /// Recognition fit/error statistic used to compare candidates.
    pub error: f64,
    /// Estimated number of encoded symbol modules.
    pub module_count: i64,
    /// Fully framed ITF bodies that failed the current subtype or length selection.
    pub(crate) rejected: ItfRejectedSpans,
}

impl DecodeRunResult {
    /// Initialize an unaccepted, incomplete reusable pattern result with empty text and label.
    pub fn new() -> Self {
        let mut __field_complete = false;
        let mut __field_accepted = false;
        let mut __field_text = String::new();
        let mut __field_symbology = String::new();
        let mut __field_start_run = 0;
        let mut __field_end_run = 0;
        let mut __field_error = 0.0;
        let mut __field_module_count = 0;
        '__ctor_23: {
            __field_complete = false;
            __field_accepted = false;
            __field_text = "".to_string();
            __field_symbology = "".to_string();
            __field_start_run = -1_i64;
            __field_end_run = -1_i64;
            __field_error = 1e+30_f64;
            __field_module_count = 0_i64;
        }
        DecodeRunResult {
            complete: __field_complete,
            accepted: __field_accepted,
            inverted: false,
            text: __field_text,
            symbology: __field_symbology,
            start_run: __field_start_run,
            end_run: __field_end_run,
            error: __field_error,
            module_count: __field_module_count,
            rejected: ItfRejectedSpans::EMPTY,
        }
    }

    /// Reset active metadata/results for reuse while retaining allocated scratch capacity.
    pub fn reset(&mut self) {
        { let __barry_value = false; self.complete = __barry_value; };
        { let __barry_value = false; self.accepted = __barry_value; };
        self.inverted = false;
        self.text.clear();
        self.symbology.clear();
        { let __barry_value = -1_i64; self.start_run = __barry_value; };
        { let __barry_value = -1_i64; self.end_run = __barry_value; };
        { let __barry_value = 1e+30_f64; self.error = __barry_value; };
        { let __barry_value = 0_i64; self.module_count = __barry_value; };
        if has_itf_evidence(&self.rejected) { self.rejected.clear(); }
    }
}

/// Allocate the fixed five run-evidence slots in the supplied pool.
pub fn decode_run_inputs(records: &mut RecordPool) -> RunInputSlots { records.run_input_slots(5) }

/// Allocate the fixed 50 pattern-result slots in the supplied pool.
pub fn decode_run_results(records: &mut RecordPool) -> RunResultSlots { records.run_result_slots(50) }

/// Fixed 50-job pattern wave: five families by threshold/direction hypotheses.
#[derive(Debug)]
pub struct DecodeRunWave {
    /// Per-job family tags aligned with result slots.
    pub families: crate::buffers::I64Buffer,
    /// Per-job threshold-mode indices.
    pub thresholds: crate::buffers::I64Buffer,
    /// Per-job reversed-reading flags encoded as integer tags.
    pub reverse_flags: crate::buffers::I64Buffer,
    /// Per-job active run counts.
    pub counts: crate::buffers::I64Buffer,
    /// Per-job initial dark-run flags encoded as integer tags.
    pub first_blacks: crate::buffers::I64Buffer,
    /// Per-job lifecycle tags: queued, running, complete, cancelled or deadline.
    pub states: crate::buffers::I64Buffer,
    /// Pool-retained result slots aligned with job indices.
    pub results: RunResultSlots,
}

impl DecodeRunWave {
    /// Allocate fixed metadata/result storage for 50 pattern jobs in the supplied pool.
    pub fn new(records: &mut RecordPool) -> Self {
        let mut __field_families: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_thresholds: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_reverse_flags: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_counts: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_first_blacks: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_states: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let __field_results: RunResultSlots;
        '__ctor_24: {
            __field_families = crate::buffers::filled_i64(0_i64, usize::try_from(50_i64).expect("negative capacity"));
            __field_thresholds = crate::buffers::filled_i64(0_i64, usize::try_from(50_i64).expect("negative capacity"));
            __field_reverse_flags = crate::buffers::filled_i64(0_i64, usize::try_from(50_i64).expect("negative capacity"));
            __field_counts = crate::buffers::filled_i64(0_i64, usize::try_from(50_i64).expect("negative capacity"));
            __field_first_blacks = crate::buffers::filled_i64(0_i64, usize::try_from(50_i64).expect("negative capacity"));
            __field_states = crate::buffers::filled_i64(0_i64, usize::try_from(50_i64).expect("negative capacity"));
            __field_results = decode_run_results(records);
            let mut task: i64 = 0_i64;
            while task < 50_i64 {
                { let __barry_value = { let __barry_left: i64 = task; let __barry_right: i64 = 10_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }; let __barry_index = crate::numeric::checked_scratch_index(task); __field_families[__barry_index] = __barry_value; };
                { let __barry_value = { let __barry_left: i64 = { let __barry_left: i64 = task; let __barry_right: i64 = 10_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }; let __barry_right: i64 = 2_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }; let __barry_index = crate::numeric::checked_scratch_index(task); __field_thresholds[__barry_index] = __barry_value; };
                { let __barry_value = { let __barry_left: i64 = task; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }; let __barry_index = crate::numeric::checked_scratch_index(task); __field_reverse_flags[__barry_index] = __barry_value; };
                { let __barry_value = unsafe { CANCELLED }; let __barry_index = crate::numeric::checked_scratch_index(task); __field_states[__barry_index] = __barry_value; };
                task += 1_i64;
            }
        }
        DecodeRunWave {
            families: __field_families,
            thresholds: __field_thresholds,
            reverse_flags: __field_reverse_flags,
            counts: __field_counts,
            first_blacks: __field_first_blacks,
            states: __field_states,
            results: __field_results,
        }
    }

    /// Reset active metadata/results for reuse while retaining allocated scratch capacity.
    pub fn reset(&mut self, records: &RecordPool) {
        let mut task: i64 = 0_i64;
        while task < 50_i64 {
            { let __barry_value = { let __barry_left: i64 = task; let __barry_right: i64 = 10_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }; let __barry_index = crate::numeric::checked_scratch_index(task); self.families[__barry_index] = __barry_value; };
            { let __barry_value = { let __barry_left: i64 = { let __barry_left: i64 = task; let __barry_right: i64 = 10_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }; let __barry_right: i64 = 2_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }; let __barry_index = crate::numeric::checked_scratch_index(task); self.thresholds[__barry_index] = __barry_value; };
            { let __barry_value = { let __barry_left: i64 = task; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }; let __barry_index = crate::numeric::checked_scratch_index(task); self.reverse_flags[__barry_index] = __barry_value; };
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(task); self.counts[__barry_index] = __barry_value; };
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(task); self.first_blacks[__barry_index] = __barry_value; };
            { let __barry_value = unsafe { CANCELLED }; let __barry_index = crate::numeric::checked_scratch_index(task); self.states[__barry_index] = __barry_value; };
            let result: &RefCell<DecodeRunResult> = self.results.get(records, task);
            result.borrow_mut().reset();
            task += 1_i64;
        }
    }
}

/// Exclusive reusable pattern decoder instances for one execution lane.
#[derive(Debug)]
pub struct DecodePatternLane {
    /// Retained EAN/UPC pattern decoder.
    pub ean: EANDecoder,
    /// Retained Code 128 pattern decoder.
    pub code128: Code128Decoder,
    /// Retained Code 39 pattern decoder.
    pub code39: Code39Decoder,
    /// Retained Code 93 pattern decoder.
    pub code93: Code93Decoder,
    /// Retained ITF pattern decoder.
    pub itf: ITFDecoder,
}

impl DecodePatternLane {
    /// Construct one reusable decoder per linear pattern family; no per-leaf decoder construction is needed.
    pub fn new() -> Self {
        Self {
            ean: EANDecoder::new(),
            code128: Code128Decoder::new(),
            code39: Code39Decoder::new(),
            code93: Code93Decoder::new(),
            itf: ITFDecoder::new(),
        }
    }

    /// Run the selected admitted recognition operation into reusable result storage.
    /// Completion is independent of acceptance; disabled hypotheses do not become postfiltered results.
    pub fn execute(&mut self, runs: &[f64], count: i64, first_black: bool, family: i64,
        requested: SymbologySet, retail_subtypes: EanUpcSubtypeSet, itf_options: ItfOptions,
        deadline: f64, output: &mut DecodeRunResult) {
        output.reset();
        if !pattern_family_enabled(family, requested, itf_options) {
            output.complete = true;
            return;
        }
        if perf_counter() >= deadline { return; }
        if count > pattern_run_limit(family, requested, itf_options) {
            output.complete = true;
            return;
        }
        let accepted = match family {
            FAMILY_EAN_UPC => {
                self.ean.set_subtypes(retail_subtypes);
                let normal = self.ean.decode_runs(runs, count, first_black);
                // Retry only a credible dark field bounded by two observed
                // dark quiet runs. Reuse the same crossings and their indices.
                let inverted = !normal && first_black && count >= 33 && count % 2 == 1
                    && runs[0] >= 8. && runs.get(count as usize - 1).is_some_and(|&last| last >= 8.)
                    && perf_counter() < deadline
                    && self.ean.decode_runs(runs, count, false) && self.ean.error <= 0.055;
                output.inverted = inverted;
                if normal || inverted {
                    let modules = match self.ean.symbology.as_str() {
                        "EAN_8" => 67,
                        "UPC_E" => 51,
                        _ => 95,
                    };
                    Some((&self.ean.text, &self.ean.symbology, self.ean.start_run, self.ean.end_run, self.ean.error, modules))
                } else { None }
            }
            FAMILY_CODE128 => {
                if self.code128.decode_runs(runs, count, first_black) {
                    Some((&self.code128.text, &self.code128.symbology, self.code128.start_run, self.code128.end_run, self.code128.error, self.code128.total_modules))
                } else { None }
            }
            FAMILY_CODE39 => {
                if self.code39.decode_runs(runs, count, first_black) {
                    Some((&self.code39.text, &self.code39.symbology, self.code39.start_run, self.code39.end_run, self.code39.error, self.code39.total_modules))
                } else { None }
            }
            FAMILY_CODE93 => {
                if self.code93.decode_runs(runs, count, first_black) {
                    Some((&self.code93.text, &self.code93.symbology, self.code93.start_run, self.code93.end_run, self.code93.error, self.code93.total_modules))
                } else { None }
            }
            FAMILY_ITF => {
                self.itf.set_options(itf_options);
                let accepted = self.itf.decode_runs_before(runs, count, first_black, deadline);
                if perf_counter() >= deadline { return; }
                if has_itf_evidence(&self.itf.rejected) { output.rejected = self.itf.rejected; }
                if accepted {
                    Some((&self.itf.text, &self.itf.symbology, self.itf.start_run, self.itf.end_run, self.itf.error, self.itf.total_modules))
                } else { None }
            }
            _ => panic!("unknown decoding pattern family"),
        };
        if let Some((text, kind, start, end, error, modules)) = accepted {
            output.accepted = true;
            output.text.clone_from(text);
            output.symbology.clone_from(kind);
            output.start_run = start;
            output.end_run = end;
            output.error = error;
            output.module_count = modules;
        }
        output.complete = true;
    }
}

/// Choose the binary32 minimum using the implementation's explicit tie/NaN handling.
pub fn barry_core__dn_min32(a: f32, b: f32) -> f32 {
    if a != a {
        return a;
    }
    if b != b {
        return b;
    }
    if (a == f32((0.0_f64) as f64)) && (b == f32((0.0_f64) as f64)) {
        return -f32_add(-a, -b);
    }
    if a < b {
        return a;
    }
    return b;
}

/// Choose the binary32 maximum using the implementation's explicit tie/NaN handling.
pub fn barry_core__dn_max32(a: f32, b: f32) -> f32 {
    if a != a {
        return a;
    }
    if b != b {
        return b;
    }
    if (a == f32((0.0_f64) as f64)) && (b == f32((0.0_f64) as f64)) {
        return f32_add(a, b);
    }
    if a > b {
        return a;
    }
    return b;
}

/// Interpolate a profile at a sample-space coordinate with endpoint handling.
#[inline(always)]
pub fn barry_core__dn_sample(profile: &[f64], count: i64, coordinate: f64) -> f64 {
    let clipped: f64 = maximum(0.0_f64, minimum(to_f64(&((count - 1_i64))), coordinate));
    let lower: i64 = to_i64(&(clipped));
    let fraction: f64 = clipped - to_f64(&(lower));
    return (profile[crate::numeric::checked_scratch_index(lower)] * (1.0_f64 - fraction)) + (profile[crate::numeric::checked_scratch_index(minimum(lower + 1_i64, count - 1_i64))] * fraction);
}

/// Stable merge ordering of score indices with retained work storage; false reports expiry.
pub fn barry_core__dn_order(scores: &[f64], indices: &mut [i64], work: &mut [i64], count: i64, deadline: f64) -> bool {
    let _i: i64 = 0_i64;
    let _out: i64 = 0_i64;
    let mut width: i64 = 0_i64;
    let mut start: i64 = 0_i64;
    let mut middle: i64 = 0_i64;
    let mut end: i64 = 0_i64;
    let mut a: i64 = 0_i64;
    let mut b: i64 = 0_i64;
    let mut take_a: bool = false;
    for i in 0_i64..count {
        if (({ let __barry_left: i64 = i; let __barry_right: i64 = 256_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
            return false;
        }
        { let __barry_value = i; let __barry_index = crate::numeric::checked_scratch_index(i); indices[__barry_index] = __barry_value; };
    }
    width = 1_i64;
    while width < count {
        start = 0_i64;
        while start < count {
            middle = minimum(start + width, count);
            end = minimum(start + (2_i64 * width), count);
            a = start;
            b = middle;
            for out in start..end {
                if (({ let __barry_left: i64 = out; let __barry_right: i64 = 256_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                    return false;
                }
                take_a = b >= end;
                if (a < middle) && (b < end) {
                    take_a = scores[crate::numeric::checked_scratch_index(indices[crate::numeric::checked_scratch_index(a)])] <= scores[crate::numeric::checked_scratch_index(indices[crate::numeric::checked_scratch_index(b)])];
                }
                if a >= middle {
                    take_a = false;
                }
                if take_a {
                    { let __barry_value = indices[crate::numeric::checked_scratch_index(a)]; let __barry_index = crate::numeric::checked_scratch_index(out); work[__barry_index] = __barry_value; };
                    a += 1_i64;
                } else {
                    { let __barry_value = indices[crate::numeric::checked_scratch_index(b)]; let __barry_index = crate::numeric::checked_scratch_index(out); work[__barry_index] = __barry_value; };
                    b += 1_i64;
                }
            }
            start = end;
        }
        for i in 0_i64..count {
            if (({ let __barry_left: i64 = i; let __barry_right: i64 = 256_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return false;
            }
            { let __barry_value = work[crate::numeric::checked_scratch_index(i)]; let __barry_index = crate::numeric::checked_scratch_index(i); indices[__barry_index] = __barry_value; };
        }
        width *= 2_i64;
    }
    return true;
}

/// Filter/compact guard scores and their aligned amplitudes, positions and widths.
pub fn barry_core__dn_guard_candidates(scores: &mut [f64], amplitudes: &mut [f64], positions: &mut [f64], widths: &mut [f64], count: i64, maximum_error: f64, deadline: f64) -> i64 {
    let _i: i64 = 0_i64;
    let mut kept: i64 = 0_i64;
    let mut score: f64 = 0.0_f64;
    if perf_counter() >= deadline {
        return -1_i64;
    }
    for i in 0_i64..count {
        if (({ let __barry_left: i64 = i; let __barry_right: i64 = 256_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
            return -1_i64;
        }
        score = scores[crate::numeric::checked_scratch_index(i)];
        if score != score {
            panic!("{}", "NaN guard candidate score".to_string());
        }
    }
    for i in 0_i64..count {
        if (({ let __barry_left: i64 = i; let __barry_right: i64 = 256_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
            return -1_i64;
        }
        score = scores[crate::numeric::checked_scratch_index(i)];
        if score <= maximum_error {
            if kept != i {
                { let __barry_value = score; let __barry_index = crate::numeric::checked_scratch_index(kept); scores[__barry_index] = __barry_value; };
                { let __barry_value = amplitudes[crate::numeric::checked_scratch_index(i)]; let __barry_index = crate::numeric::checked_scratch_index(kept); amplitudes[__barry_index] = __barry_value; };
                { let __barry_value = positions[crate::numeric::checked_scratch_index(i)]; let __barry_index = crate::numeric::checked_scratch_index(kept); positions[__barry_index] = __barry_value; };
                { let __barry_value = widths[crate::numeric::checked_scratch_index(i)]; let __barry_index = crate::numeric::checked_scratch_index(kept); widths[__barry_index] = __barry_value; };
            }
            kept += 1_i64;
        }
    }
    if perf_counter() >= deadline {
        return -1_i64;
    }
    return kept;
}

/// Select separated low-error guards into the caller's offset/limit output window.
pub fn barry_core__dn_guard_select(errors: &[f64], amplitudes: &[f64], positions: &[f64], widths: &[f64], indices: &[i64], count: i64, maximum_error: f64, guards: &mut [f64], offset: i64, limit: i64) -> i64 {
    let _rank: i64 = 0_i64;
    let mut index: i64 = 0_i64;
    let _old: i64 = 0_i64;
    let mut base: i64 = 0_i64;
    let mut selected: i64 = 0_i64;
    let mut position: f64 = 0.0_f64;
    let mut width: f64 = 0.0_f64;
    let mut old_position: f64 = 0.0_f64;
    let mut old_width: f64 = 0.0_f64;
    let mut duplicate: bool = false;
    for rank in 0_i64..minimum(2048_i64, count) {
        index = to_i64(&(indices[crate::numeric::checked_scratch_index(rank)]));
        if (index < 0_i64) || (index >= count) {
            panic!("{}", "invalid guard selection index".to_string());
        }
        position = to_f64(&(positions[crate::numeric::checked_scratch_index(index)]));
        width = to_f64(&(widths[crate::numeric::checked_scratch_index(index)]));
        if (!f64_isfinite(position)) || (!f64_isfinite(width)) || (width <= 0.0_f64) {
            panic!("{}", "invalid guard selection geometry".to_string());
        }
    }
    for rank in 0_i64..minimum(2048_i64, count) {
        index = to_i64(&(indices[crate::numeric::checked_scratch_index(rank)]));
        if to_f64(&(errors[crate::numeric::checked_scratch_index(index)])) > maximum_error {
            break;
        }
        position = to_f64(&(positions[crate::numeric::checked_scratch_index(index)]));
        width = to_f64(&(widths[crate::numeric::checked_scratch_index(index)]));
        duplicate = false;
        for old in 0_i64..selected {
            base = offset + (old * 4_i64);
            old_position = to_f64(&(guards[crate::numeric::checked_scratch_index(base)]));
            old_width = to_f64(&(guards[crate::numeric::checked_scratch_index(base + 1_i64)]));
            if (((position - old_position)).abs() < (0.8_f64 * minimum(width, old_width))) && ((((((width as f64) / (old_width as f64)) - 1.0_f64)).abs()) < 0.2_f64) {
                duplicate = true;
            }
        }
        if !duplicate {
            base = offset + (selected * 4_i64);
            { let __barry_value = position; let __barry_index = crate::numeric::checked_scratch_index(base); guards[__barry_index] = __barry_value; };
            { let __barry_value = width; let __barry_index = crate::numeric::checked_scratch_index(base + 1_i64); guards[__barry_index] = __barry_value; };
            { let __barry_value = errors[crate::numeric::checked_scratch_index(index)]; let __barry_index = crate::numeric::checked_scratch_index(base + 2_i64); guards[__barry_index] = __barry_value; };
            { let __barry_value = amplitudes[crate::numeric::checked_scratch_index(index)]; let __barry_index = crate::numeric::checked_scratch_index(base + 3_i64); guards[__barry_index] = __barry_value; };
            selected += 1_i64;
            if selected == limit {
                break;
            }
        }
    }
    return selected;
}

/// Reusable evidence banks and adaptive-threshold statistics for one profile.
#[derive(Debug)]
pub struct DecodeEvidencePreparation {
    /// Retained sorted intensity scratch for active profile evidence.
    pub ordered: crate::buffers::F64Buffer,
    /// Retained intensity prefix sums for adaptive thresholds.
    pub prefix: crate::buffers::F64Buffer,
    /// Retained local dark-level evidence.
    pub black: crate::buffers::F64Buffer,
    /// Retained local light-level evidence.
    pub white: crate::buffers::F64Buffer,
    /// Prepared lower intensity statistic.
    pub low: f64,
    /// Prepared upper intensity statistic.
    pub high: f64,
    /// Adaptive evidence window size in samples.
    pub window: i64,
    /// Whether the prepared evidence is enabled for extraction.
    pub enabled: bool,
}

/// Check whether a bounded prefix is eligible for the specialized evidence sorting path.
#[inline]
pub(crate) fn __barry_decoding_sort_prefix_supported(values: &[f64], count: i64) -> bool {
    if count < 0 || count > 2048 || count as usize > values.len() {
        return false;
    }
    for value in &values[..count as usize] {
        if !value.is_finite() || value.to_bits() == 0x8000_0000_0000_0000_u64 {
            return false;
        }
    }
    true
}

impl DecodeEvidencePreparation {
    /// Allocate the 2048-sample ordered/prefix/black/white evidence banks before extraction.
    pub fn new() -> Self {
        let mut __field_ordered: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_prefix: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_black: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_white: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_low = 0.0;
        let mut __field_high = 0.0;
        let mut __field_window = 0;
        let mut __field_enabled = false;
        '__ctor_26: {
            __field_ordered = crate::buffers::filled_f64(0.0_f64, usize::try_from(2048_i64).expect("negative capacity"));
            __field_prefix = crate::buffers::filled_f64(0.0_f64, usize::try_from(2048_i64).expect("negative capacity"));
            __field_black = crate::buffers::filled_f64(0.0_f64, usize::try_from(2048_i64).expect("negative capacity"));
            __field_white = crate::buffers::filled_f64(0.0_f64, usize::try_from(2048_i64).expect("negative capacity"));
            __field_low = 0.0_f64;
            __field_high = 0.0_f64;
            __field_window = 15_i64;
            __field_enabled = false;
        }
        DecodeEvidencePreparation {
            ordered: __field_ordered,
            prefix: __field_prefix,
            black: __field_black,
            white: __field_white,
            low: __field_low,
            high: __field_high,
            window: __field_window,
            enabled: __field_enabled,
        }
    }

    /// Prepare sorted intensities, prefix sums and adaptive black/white evidence for one profile span.
    /// False indicates expiry; preparation must complete before run extraction consumes it.
    pub fn prepare(&mut self, profile: &[f64], nominal_count: i64, start: i64, n: i64, deadline: f64) -> bool {
        { let __barry_value = false; self.enabled = __barry_value; };
        if (n < 0_i64) || (n > 2048_i64) || (start < 0_i64) || ((profile.len() as i64) < (start + n)) || (nominal_count < 1_i64) || (nominal_count > 2048_i64) {
            panic!("{}", "invalid shared run preparation".to_string());
        }
        if perf_counter() >= deadline {
            return false;
        }
        if n < 2_i64 {
            return true;
        }
        let mut finite_profile: bool = true;
        let _i: i64;
        for i in 0_i64..n {
            { let __barry_value = profile[crate::numeric::checked_scratch_index(start + i)]; let __barry_index = crate::numeric::checked_scratch_index(i); self.ordered[__barry_index] = __barry_value; };
            if !f64_isfinite(to_f64(&(profile[crate::numeric::checked_scratch_index(start + i)]))) {
                finite_profile = false;
            }
        }
        if __barry_decoding_sort_prefix_supported(&self.ordered, n) {
if perf_counter() >= deadline { return false; }
self.ordered[..n as usize].sort_unstable_by(|left, right| left.partial_cmp(right).expect("audited finite decoding sort"));
} else {
let mut merge_width: i64 = 1_i64;
        while merge_width < n {
            let mut base: i64 = 0_i64;
            while base < n {
                if (({ let __barry_left: i64 = base; let __barry_right: i64 = 64_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                    return false;
                }
                let middle: i64 = minimum(base + merge_width, n);
                let end: i64 = minimum(base + (2_i64 * merge_width), n);
                let mut left: i64 = base;
                let mut right: i64 = middle;
                for out in base..end {
                    let mut take_left: bool = right >= end;
                    if (left < middle) && (right < end) {
                        take_left = to_f64(&(self.ordered[crate::numeric::checked_scratch_index(left)])) <= to_f64(&(self.ordered[crate::numeric::checked_scratch_index(right)]));
                    }
                    if left >= middle {
                        take_left = false;
                    }
                    if take_left {
                        { let __barry_value = to_f64(&(self.ordered[crate::numeric::checked_scratch_index(left)])); let __barry_index = crate::numeric::checked_scratch_index(out); self.prefix[__barry_index] = __barry_value; };
                        left += 1_i64;
                    } else {
                        { let __barry_value = to_f64(&(self.ordered[crate::numeric::checked_scratch_index(right)])); let __barry_index = crate::numeric::checked_scratch_index(out); self.prefix[__barry_index] = __barry_value; };
                        right += 1_i64;
                    }
                }
                base += ((2_i64 * merge_width)) as i64;
            }
            for i in 0_i64..n {
                { let __barry_value = to_f64(&(self.prefix[crate::numeric::checked_scratch_index(i)])); let __barry_index = crate::numeric::checked_scratch_index(i); self.ordered[__barry_index] = __barry_value; };
            }
            merge_width *= 2_i64;
        }
}
        let mut position: f64 = to_f64(&((n - 1_i64))) * 0.1_f64;
        let mut k: i64 = to_i64(&(position));
        let low: f64 = to_f64(&(self.ordered[crate::numeric::checked_scratch_index(k)])) + ((to_f64(&(self.ordered[crate::numeric::checked_scratch_index(minimum(k + 1_i64, n - 1_i64))])) - to_f64(&(self.ordered[crate::numeric::checked_scratch_index(k)]))) * (position - to_f64(&(k))));
        position = to_f64(&((n - 1_i64))) * 0.9_f64;
        k = to_i64(&(position));
        let high: f64 = to_f64(&(self.ordered[crate::numeric::checked_scratch_index(k)])) + ((to_f64(&(self.ordered[crate::numeric::checked_scratch_index(minimum(k + 1_i64, n - 1_i64))])) - to_f64(&(self.ordered[crate::numeric::checked_scratch_index(k)]))) * (position - to_f64(&(k))));
        if perf_counter() >= deadline {
            return false;
        }
        { let __barry_value = low; self.low = __barry_value; };
        { let __barry_value = high; self.high = __barry_value; };
        if (high - low) < 12.0_f64 {
            return true;
        }
        let window: i64 = maximum(15_i64, { let __barry_left: i64 = nominal_count; let __barry_right: i64 = 22_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) | 1_i64;
        let half: i64 = { let __barry_left: i64 = window; let __barry_right: i64 = 2_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
        if finite_profile {
            for i in 0_i64..n {
                if (({ let __barry_left: i64 = i; let __barry_right: i64 = 64_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                    return false;
                }
                if ({ let __barry_left: i64 = i; let __barry_right: i64 = window; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64 {
                    { let __barry_value = profile[crate::numeric::checked_scratch_index(start + i)]; let __barry_index = crate::numeric::checked_scratch_index(i); self.ordered[__barry_index] = __barry_value; };
                    { let __barry_value = profile[crate::numeric::checked_scratch_index(start + i)]; let __barry_index = crate::numeric::checked_scratch_index(i); self.prefix[__barry_index] = __barry_value; };
                } else {
                    { let __barry_value = to_f64(&(minimum(to_f64(&(self.ordered[crate::numeric::checked_scratch_index(i - 1_i64)])), profile[crate::numeric::checked_scratch_index(start + i)]))); let __barry_index = crate::numeric::checked_scratch_index(i); self.ordered[__barry_index] = __barry_value; };
                    { let __barry_value = to_f64(&(maximum(to_f64(&(self.prefix[crate::numeric::checked_scratch_index(i - 1_i64)])), profile[crate::numeric::checked_scratch_index(start + i)]))); let __barry_index = crate::numeric::checked_scratch_index(i); self.prefix[__barry_index] = __barry_value; };
                }
            }
            let mut i: i64 = n - 1_i64;
            while i > (-1_i64) {
                if (({ let __barry_left: i64 = i; let __barry_right: i64 = 64_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                    return false;
                }
                if (i == (n - 1_i64)) || (({ let __barry_left: i64 = i + 1_i64; let __barry_right: i64 = window; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) {
                    { let __barry_value = profile[crate::numeric::checked_scratch_index(start + i)]; let __barry_index = crate::numeric::checked_scratch_index(i); self.black[__barry_index] = __barry_value; };
                    { let __barry_value = profile[crate::numeric::checked_scratch_index(start + i)]; let __barry_index = crate::numeric::checked_scratch_index(i); self.white[__barry_index] = __barry_value; };
                } else {
                    { let __barry_value = to_f64(&(minimum(profile[crate::numeric::checked_scratch_index(start + i)], to_f64(&(self.black[crate::numeric::checked_scratch_index(i + 1_i64)]))))); let __barry_index = crate::numeric::checked_scratch_index(i); self.black[__barry_index] = __barry_value; };
                    { let __barry_value = to_f64(&(maximum(profile[crate::numeric::checked_scratch_index(start + i)], to_f64(&(self.white[crate::numeric::checked_scratch_index(i + 1_i64)]))))); let __barry_index = crate::numeric::checked_scratch_index(i); self.white[__barry_index] = __barry_value; };
                }
                i -= 1 as i64;
            }
            let mut minimum: f64 = 0.0_f64;
            let mut maximum: f64 = 0.0_f64;
            let mut i: i64 = n - 1_i64;
            while i > (-1_i64) {
                if (({ let __barry_left: i64 = i; let __barry_right: i64 = 64_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                    return false;
                }
                let window_left: i64 = crate::numeric::maximum(0_i64, i - half);
                let window_right: i64 = crate::numeric::minimum(n - 1_i64, i + half);
                if ({ let __barry_left: i64 = window_left; let __barry_right: i64 = window; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) != ({ let __barry_left: i64 = window_right; let __barry_right: i64 = window; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) {
                    minimum = crate::numeric::minimum(to_f64(&(self.black[crate::numeric::checked_scratch_index(window_left)])), to_f64(&(self.ordered[crate::numeric::checked_scratch_index(window_right)])));
                    maximum = crate::numeric::maximum(to_f64(&(self.white[crate::numeric::checked_scratch_index(window_left)])), to_f64(&(self.prefix[crate::numeric::checked_scratch_index(window_right)])));
                } else if ({ let __barry_left: i64 = window_left; let __barry_right: i64 = window; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64 {
                    minimum = to_f64(&(self.ordered[crate::numeric::checked_scratch_index(window_right)]));
                    maximum = to_f64(&(self.prefix[crate::numeric::checked_scratch_index(window_right)]));
                } else {
                    minimum = to_f64(&(self.black[crate::numeric::checked_scratch_index(window_left)]));
                    maximum = to_f64(&(self.white[crate::numeric::checked_scratch_index(window_left)]));
                }
                { let __barry_value = to_f64(&(crate::numeric::minimum(255.0_f64, minimum))); let __barry_index = crate::numeric::checked_scratch_index(i); self.black[__barry_index] = __barry_value; };
                { let __barry_value = to_f64(&(crate::numeric::maximum(0.0_f64, maximum))); let __barry_index = crate::numeric::checked_scratch_index(i); self.white[__barry_index] = __barry_value; };
                i -= 1 as i64;
            }
        } else {
            for i in 0_i64..n {
                if (({ let __barry_left: i64 = i; let __barry_right: i64 = 64_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                    return false;
                }
                let mut black: f64 = 255.0_f64;
                let mut white: f64 = 0.0_f64;
                for j in 0_i64..window {
                    let value: f64 = profile[crate::numeric::checked_scratch_index(start + maximum(0_i64, minimum(n - 1_i64, (i + j) - half)))];
                    black = minimum(black, value);
                    white = maximum(white, value);
                }
                { let __barry_value = black; let __barry_index = crate::numeric::checked_scratch_index(i); self.black[__barry_index] = __barry_value; };
                { let __barry_value = white; let __barry_index = crate::numeric::checked_scratch_index(i); self.white[__barry_index] = __barry_value; };
            }
        }
        let first_value: f64 = profile[crate::numeric::checked_scratch_index(start)];
        let mut total: f64 = 0.0_f64;
        for _j in 0_i64..half {
            total += first_value;
        }
        for i in 0_i64..n {
            if (({ let __barry_left: i64 = i; let __barry_right: i64 = 64_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return false;
            }
            total += profile[crate::numeric::checked_scratch_index(start + i)];
            { let __barry_value = total; let __barry_index = crate::numeric::checked_scratch_index(i); self.prefix[__barry_index] = __barry_value; };
        }
        if perf_counter() >= deadline {
            return false;
        }
        { let __barry_value = window; self.window = __barry_value; };
        { let __barry_value = true; self.enabled = __barry_value; };
        return true;
    }
}

/// Exclusive numerical scratch for sampling, guard fitting and digit correlations.
#[derive(Debug)]
pub struct DecodeNumericalLane {
    /// Retained sampled guard-model observations.
    pub guard_observed: crate::buffers::F64Buffer,
    /// Retained guard-model score scratch.
    pub guard_scores: crate::buffers::F64Buffer,
    /// Retained binary32 digit observation scratch.
    pub observed: crate::buffers::F32Buffer,
    /// Active run count produced by the last run extraction.
    pub encoded_count: i64,
    /// Dark/light flag for the first extracted run.
    pub encoded_first_black: bool,
    /// Retained integer directional accumulation scratch.
    pub sum_x: crate::buffers::I64Buffer,
    /// Retained integer directional accumulation scratch.
    pub sum_y: crate::buffers::I64Buffer,
    /// Most recently fitted guard error.
    pub guard_error: f64,
    /// Most recently fitted guard intensity amplitude.
    pub guard_amplitude: f64,
}

impl DecodeNumericalLane {
    /// Allocate retained guard, digit-observation and directional-accumulation scratch for this lane.
    pub fn new() -> Self {
        let mut __field_guard_observed: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_guard_scores: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_observed: crate::buffers::F32Buffer = crate::buffers::empty_f32();
        let mut __field_encoded_count = 0;
        let mut __field_encoded_first_black = false;
        let mut __field_sum_x: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_sum_y: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_guard_error = 0.0;
        let mut __field_guard_amplitude = 0.0;
        '__ctor_27: {
            __field_guard_observed = crate::buffers::filled_f64(0.0_f64, usize::try_from(14_i64).expect("negative capacity"));
            __field_guard_scores = crate::buffers::filled_f64(0.0_f64, usize::try_from(28_i64).expect("negative capacity"));
            __field_observed = crate::buffers::filled_f32(f32(0.0_f64), usize::try_from(28_i64).expect("negative capacity"));
            __field_encoded_count = 0_i64;
            __field_encoded_first_black = false;
            __field_sum_x = crate::buffers::filled_i64(0_i64, usize::try_from(8_i64).expect("negative capacity"));
            __field_sum_y = crate::buffers::filled_i64(0_i64, usize::try_from(8_i64).expect("negative capacity"));
            __field_guard_error = 0.0_f64;
            __field_guard_amplitude = 0.0_f64;
        }
        DecodeNumericalLane {
            guard_observed: __field_guard_observed,
            guard_scores: __field_guard_scores,
            observed: __field_observed,
            encoded_count: __field_encoded_count,
            encoded_first_black: __field_encoded_first_black,
            sum_x: __field_sum_x,
            sum_y: __field_sum_y,
            guard_error: __field_guard_error,
            guard_amplitude: __field_guard_amplitude,
        }
    }

    /// Fit the selected guard model at a profile position/width and retain its error and amplitude.
    pub fn _guard(&mut self, profile: &[f64], count: i64, minimum_amplitude: f64, maximum_amplitude: f64, kind: i64, position: f64, width: f64) {
        let mut size: i64 = 0_i64;
        let _j: i64 = 0_i64;
        let _model: i64 = 0_i64;
        let mut mean: f64 = 0.0_f64;
        let mut axis_norm: f64 = 0.0_f64;
        let mut x: f64 = 0.0_f64;
        let mut axis: f64 = 0.0_f64;
        let mut slope: f64 = 0.0_f64;
        let mut energy: f64 = 0.0_f64;
        let mut best: f64 = 0.0_f64;
        let mut dot: f64 = 0.0_f64;
        let mut norm: f64 = 0.0_f64;
        #[cfg(not(all(target_arch = "aarch64", not(target_family = "wasm"))))]
        let mut template: f64 = 0.0_f64;
        let mut amplitude: f64 = 0.0_f64;
        let mut explained: f64 = 0.0_f64;
        let mut first: f64 = 0.0_f64;
        let mut last: f64 = 0.0_f64;
        size = 14_i64;
        if kind == 1_i64 {
            size = 10_i64;
        }
        mean = 0.0_f64;
        axis_norm = 0.0_f64;
        let mut observed_value: f64;
        for j in 0_i64..size {
            x = asset_get_GRAY_GUARD_0_X(j);
            axis = asset_get_GRAY_GUARD_0_AXIS(j);
            if kind == 1_i64 {
                x = asset_get_GRAY_GUARD_1_X(j);
                axis = asset_get_GRAY_GUARD_1_AXIS(j);
            } else if kind == 2_i64 {
                x = asset_get_GRAY_GUARD_2_X(j);
                axis = asset_get_GRAY_GUARD_2_AXIS(j);
            }
            observed_value = -{ let __barry_arg_1 = count; let __barry_arg_2 = position + (width * x); barry_core__dn_sample(&*profile, __barry_arg_1, __barry_arg_2) };
            { let __barry_value = observed_value; let __barry_index = crate::numeric::checked_scratch_index(j); self.guard_observed[__barry_index] = __barry_value; };
            mean += observed_value;
            axis_norm += axis * axis;
        }
        mean /= to_f64(&(size));
        slope = 0.0_f64;
        for j in 0_i64..size {
            axis = asset_get_GRAY_GUARD_0_AXIS(j);
            if kind == 1_i64 {
                axis = asset_get_GRAY_GUARD_1_AXIS(j);
            } else if kind == 2_i64 {
                axis = asset_get_GRAY_GUARD_2_AXIS(j);
            }
            observed_value = to_f64(&(self.guard_observed[crate::numeric::checked_scratch_index(j)]));
            observed_value = observed_value - mean;
            { let __barry_value = observed_value; let __barry_index = crate::numeric::checked_scratch_index(j); self.guard_observed[__barry_index] = __barry_value; };
            slope += observed_value * axis;
        }
        slope /= axis_norm;
        energy = 0.0_f64;
        for j in 0_i64..size {
            axis = asset_get_GRAY_GUARD_0_AXIS(j);
            if kind == 1_i64 {
                axis = asset_get_GRAY_GUARD_1_AXIS(j);
            } else if kind == 2_i64 {
                axis = asset_get_GRAY_GUARD_2_AXIS(j);
            }
            observed_value = to_f64(&(self.guard_observed[crate::numeric::checked_scratch_index(j)]));
            observed_value = observed_value - (slope * axis);
            { let __barry_value = observed_value; let __barry_index = crate::numeric::checked_scratch_index(j); self.guard_observed[__barry_index] = __barry_value; };
            energy += observed_value * observed_value;
        }
        best = -1.0_f64;
        { let __barry_value = 0.0_f64; self.guard_amplitude = __barry_value; };
        #[cfg(all(target_arch = "aarch64", not(target_family = "wasm")))]
let __barry_guard_model_dots = unsafe { match kind {
1 => __barry_guard_model_pairs::<10, _>(&self.guard_observed, asset_get_GRAY_GUARD_1_TABLE),
2 => __barry_guard_model_pairs::<14, _>(&self.guard_observed, asset_get_GRAY_GUARD_2_TABLE),
_ => __barry_guard_model_pairs::<14, _>(&self.guard_observed, asset_get_GRAY_GUARD_0_TABLE),
} };
for model in 0_i64..12_i64 {
            dot = 0.0_f64;
            norm = asset_get_GRAY_GUARD_0_NORM(model);
            #[cfg(all(target_arch = "aarch64", not(target_family = "wasm")))]
{ dot = __barry_guard_model_dots[model as usize]; }
#[cfg(not(all(target_arch = "aarch64", not(target_family = "wasm"))))]
{
for j in 0_i64..size {
                template = asset_get_GRAY_GUARD_0_TABLE(((model * size) + j));
                if (kind == 1_i64) {
                    template = asset_get_GRAY_GUARD_1_TABLE(((model * size) + j));
                } else if (kind == 2_i64) {
                    template = asset_get_GRAY_GUARD_2_TABLE(((model * size) + j));
                }
                observed_value = to_f64(&(self.guard_observed[crate::numeric::checked_scratch_index(j)]));
                dot += (observed_value * template);
            }
}
            if kind == 1_i64 {
                norm = asset_get_GRAY_GUARD_1_NORM(model);
            } else if kind == 2_i64 {
                norm = asset_get_GRAY_GUARD_2_NORM(model);
            }
            amplitude = (dot as f64) / (norm as f64);
            explained = -1.0_f64;
            if (amplitude >= minimum_amplitude) && (amplitude <= maximum_amplitude) && (dot > 0.0_f64) {
                explained = ((dot * dot) as f64) / (maximum(norm * energy, 1e-12_f64) as f64);
            }
            if (model == 0_i64) || (explained > best) {
                best = explained;
                { let __barry_value = amplitude; self.guard_amplitude = __barry_value; };
            }
        }
        first = asset_get_GRAY_GUARD_0_X(0_i64);
        last = asset_get_GRAY_GUARD_0_X(size - 1_i64);
        if kind == 1_i64 {
            first = asset_get_GRAY_GUARD_1_X(0_i64);
            last = asset_get_GRAY_GUARD_1_X(size - 1_i64);
        } else if kind == 2_i64 {
            first = asset_get_GRAY_GUARD_2_X(0_i64);
            last = asset_get_GRAY_GUARD_2_X(size - 1_i64);
        }
        { let __barry_value = 1.0_f64 - best; self.guard_error = __barry_value; };
        if ((position + (width * first)) < 0.0_f64) || ((position + (width * last)) > to_f64(&((count - 1_i64)))) || (energy < (to_f64(&(size)) * 6.25_f64)) {
            { let __barry_value = f64::INFINITY; self.guard_error = __barry_value; };
        }
    }

    /// Return binary32 observation energy using the fixed retained-sample reduction order.
    pub fn _energy(&self) -> f32 {
        let _i: i64 = 0_i64;
        let mut r0: f32 = f32_mul(self.observed[crate::numeric::checked_scratch_index(0_i64)], self.observed[crate::numeric::checked_scratch_index(0_i64)]);
        let mut r1: f32 = f32_mul(self.observed[crate::numeric::checked_scratch_index(1_i64)], self.observed[crate::numeric::checked_scratch_index(1_i64)]);
        let mut r2: f32 = f32_mul(self.observed[crate::numeric::checked_scratch_index(2_i64)], self.observed[crate::numeric::checked_scratch_index(2_i64)]);
        let mut r3: f32 = f32_mul(self.observed[crate::numeric::checked_scratch_index(3_i64)], self.observed[crate::numeric::checked_scratch_index(3_i64)]);
        let mut r4: f32 = f32_mul(self.observed[crate::numeric::checked_scratch_index(4_i64)], self.observed[crate::numeric::checked_scratch_index(4_i64)]);
        let mut r5: f32 = f32_mul(self.observed[crate::numeric::checked_scratch_index(5_i64)], self.observed[crate::numeric::checked_scratch_index(5_i64)]);
        let mut r6: f32 = f32_mul(self.observed[crate::numeric::checked_scratch_index(6_i64)], self.observed[crate::numeric::checked_scratch_index(6_i64)]);
        let mut r7: f32 = f32_mul(self.observed[crate::numeric::checked_scratch_index(7_i64)], self.observed[crate::numeric::checked_scratch_index(7_i64)]);
        for i in (8_i64..24_i64).step_by(8) {
            r0 = f32_add(r0, f32_mul(self.observed[crate::numeric::checked_scratch_index(i)], self.observed[crate::numeric::checked_scratch_index(i)]));
            r1 = f32_add(r1, f32_mul(self.observed[crate::numeric::checked_scratch_index(i + 1_i64)], self.observed[crate::numeric::checked_scratch_index(i + 1_i64)]));
            r2 = f32_add(r2, f32_mul(self.observed[crate::numeric::checked_scratch_index(i + 2_i64)], self.observed[crate::numeric::checked_scratch_index(i + 2_i64)]));
            r3 = f32_add(r3, f32_mul(self.observed[crate::numeric::checked_scratch_index(i + 3_i64)], self.observed[crate::numeric::checked_scratch_index(i + 3_i64)]));
            r4 = f32_add(r4, f32_mul(self.observed[crate::numeric::checked_scratch_index(i + 4_i64)], self.observed[crate::numeric::checked_scratch_index(i + 4_i64)]));
            r5 = f32_add(r5, f32_mul(self.observed[crate::numeric::checked_scratch_index(i + 5_i64)], self.observed[crate::numeric::checked_scratch_index(i + 5_i64)]));
            r6 = f32_add(r6, f32_mul(self.observed[crate::numeric::checked_scratch_index(i + 6_i64)], self.observed[crate::numeric::checked_scratch_index(i + 6_i64)]));
            r7 = f32_add(r7, f32_mul(self.observed[crate::numeric::checked_scratch_index(i + 7_i64)], self.observed[crate::numeric::checked_scratch_index(i + 7_i64)]));
        }
        let mut total: f32 = f32_add(f32_add(f32_add(r0, r1), f32_add(r2, r3)), f32_add(f32_add(r4, r5), f32_add(r6, r7)));
        for i in 24_i64..28_i64 {
            total = f32_add(total, f32_mul(self.observed[crate::numeric::checked_scratch_index(i)], self.observed[crate::numeric::checked_scratch_index(i)]));
        }
        return total;
    }

    /// Resample one digit/side/warp hypothesis into retained observation scratch and return its energy.
    pub fn _observe(&mut self, profile: &[f64], count: i64, envelope: &[f64], base: i64, side: i64, warp: i64, digit: i64, digits: i64) -> f32 {
        let _j: i64 = 0_i64;
        let mut low: f64 = 0.0_f64;
        let mut high: f64 = 0.0_f64;
        let mut mean: f64 = 0.0_f64;
        let mut slope: f64 = 0.0_f64;
        let mut axis_norm: f64 = 0.0_f64;
        let mut t: f64 = 0.0_f64;
        let mut warped: f64 = 0.0_f64;
        let mut raw_value: f64 = 0.0_f64;
        low = envelope[crate::numeric::checked_scratch_index((base + 4_i64) + (side * 2_i64))];
        high = envelope[crate::numeric::checked_scratch_index((base + 5_i64) + (side * 2_i64))];
        mean = 0.0_f64;
        slope = 0.0_f64;
        axis_norm = 0.0_f64;
        for j in 0_i64..28_i64 {
            t = (((to_f64(&(digit)) * 7.0_f64) + asset_get_GRAY_DIGIT_X(j)) as f64) / ((7.0_f64 * to_f64(&(digits))) as f64);
            warped = (t + (((((1.0_f64 - t) * asset_get_GRAY_WARPS(warp * 3_i64)) + (t * asset_get_GRAY_WARPS((warp * 3_i64) + 1_i64))) as f64) / ((7.0_f64 * to_f64(&(digits))) as f64))) + ((asset_get_GRAY_WARPS((warp * 3_i64) + 2_i64) * t) * (1.0_f64 - t));
            raw_value = -{ let __barry_arg_1 = count; let __barry_arg_2 = low + ((high - low) * warped); barry_core__dn_sample(&*profile, __barry_arg_1, __barry_arg_2) };
            { let __barry_value = raw_value; let __barry_index = crate::numeric::checked_scratch_index(j); self.guard_scores[__barry_index] = __barry_value; };
            mean += raw_value;
            axis_norm += asset_get_GRAY_DIGIT_AXIS(j) * asset_get_GRAY_DIGIT_AXIS(j);
        }
        mean /= 28.0_f64;
        let mut observed_value: f64;
        for j in 0_i64..28_i64 {
            observed_value = to_f64(&(self.guard_scores[crate::numeric::checked_scratch_index(j)]));
            slope += (observed_value - mean) * asset_get_GRAY_DIGIT_AXIS(j);
        }
        slope /= axis_norm;
        for j in 0_i64..28_i64 {
            observed_value = to_f64(&(self.guard_scores[crate::numeric::checked_scratch_index(j)]));
            let value: f32 = f32((((observed_value - mean) - (slope * asset_get_GRAY_DIGIT_AXIS(j)))) as f64);
            { let __barry_value = value; let __barry_index = crate::numeric::checked_scratch_index(j); self.observed[__barry_index] = __barry_value; };
        }
        return self._energy();
    }

    /// Sample half-open flattened row jobs into caller outputs offset by output_first; retain validity flags.
    pub(crate) fn sample_span(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, origins: &[f64], deltas: &[f64], columns: i64, first: i64, stop: i64, output_first: i64, values: &mut [f64], valid: &mut [i64]) {
        let _index: i64 = 0_i64;
        for index in first..stop {
            let row: i64 = { let __barry_left: i64 = index; let __barry_right: i64 = columns; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
            let column: i64 = { let __barry_left: i64 = index; let __barry_right: i64 = columns; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            let x: f64 = origins[crate::numeric::checked_scratch_index(2_i64 * row)] + (to_f64(&(column)) * deltas[crate::numeric::checked_scratch_index(2_i64 * row)]);
            let y: f64 = origins[crate::numeric::checked_scratch_index((2_i64 * row) + 1_i64)] + (to_f64(&(column)) * deltas[crate::numeric::checked_scratch_index((2_i64 * row) + 1_i64)]);
            { let __barry_value = self.pixel(pixels.clone(), width, height, stride, x, y); let __barry_index = crate::numeric::checked_scratch_index(index - output_first); values[__barry_index] = __barry_value; };
            { let __barry_value = to_i64(&(((x >= 0.0_f64) && (x <= to_f64(&((width - 1_i64)))) && (y >= 0.0_f64) && (y <= to_f64(&((height - 1_i64))))))); let __barry_index = crate::numeric::checked_scratch_index(index - output_first); valid[__barry_index] = __barry_value; };
        }
    }

    /// Bilinearly sample image coordinates from the immutable grayscale byte span.
    pub(crate) fn pixel(&self, pixels: BarryGray, width: i64, height: i64, stride: i64, x: f64, y: f64) -> f64 {
        if (x < 0.0_f64) || (y < 0.0_f64) || (x > to_f64(&((width - 1_i64)))) || (y > to_f64(&((height - 1_i64)))) {
            return 255.0_f64;
        }
        let ix: i64 = to_i64(&(x));
        let iy: i64 = to_i64(&(y));
        let dx: f64 = x - to_f64(&(ix));
        let dy: f64 = y - to_f64(&(iy));
        let right: i64 = minimum(ix + 1_i64, width - 1_i64);
        let below: i64 = minimum(iy + 1_i64, height - 1_i64);
        let upper: f64 = (to_f64(&(pixels.get((iy * stride) + ix))) * (1.0_f64 - dx)) + (to_f64(&(pixels.get((iy * stride) + right))) * dx);
        let lower: f64 = (to_f64(&(pixels.get((below * stride) + ix))) * (1.0_f64 - dx)) + (to_f64(&(pixels.get((below * stride) + right))) * dx);
        return (upper * (1.0_f64 - dy)) + (lower * dy);
    }

    /// Evaluate the half-open guard candidate span into offset error/amplitude outputs.
    pub fn guard_span(&mut self, profile: &[f64], count: i64, kind: i64, positions: &[f64], widths: &[f64], first: i64, stop: i64, output_first: i64, minimum_amplitude: f64, maximum_amplitude: f64, errors: &mut [f64], amplitudes: &mut [f64]) {
        for index in first..stop {
            { let __barry_arg_1 = count; let __barry_arg_2 = minimum_amplitude; let __barry_arg_3 = maximum_amplitude; let __barry_arg_4 = kind; let __barry_arg_5 = positions[crate::numeric::checked_scratch_index(index)]; let __barry_arg_6 = widths[crate::numeric::checked_scratch_index(index)]; self._guard(&*profile, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6) };
            { let __barry_value = self.guard_error; let __barry_index = crate::numeric::checked_scratch_index(index - output_first); errors[__barry_index] = __barry_value; };
            { let __barry_value = self.guard_amplitude; let __barry_index = crate::numeric::checked_scratch_index(index - output_first); amplitudes[__barry_index] = __barry_value; };
        }
    }

    /// Generate the selected half-open digit-observation jobs into packed 28-sample output blocks.
    pub fn observation_span(&mut self, profile: &[f64], count: i64, envelope: &[f64], envelope_offset: i64, side: i64, digits: i64, first_warp: i64, first: i64, stop: i64, output_first: i64, observed: &mut [f32], energies: &mut [f32]) {
        let _index: i64 = 0_i64;
        for index in first..stop {
            { let __barry_value = { let __barry_arg_1 = count; let __barry_arg_3 = envelope_offset; let __barry_arg_4 = side; let __barry_arg_5 = first_warp + ({ let __barry_left: i64 = index; let __barry_right: i64 = digits; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }); let __barry_arg_6 = { let __barry_left: i64 = index; let __barry_right: i64 = digits; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }; let __barry_arg_7 = digits; self._observe(&*profile, __barry_arg_1, &*envelope, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7) }; let __barry_index = crate::numeric::checked_scratch_index(index - output_first); energies[__barry_index] = __barry_value; };
            for j in 0_i64..28_i64 {
                { let __barry_value = self.observed[crate::numeric::checked_scratch_index(j)]; let __barry_index = crate::numeric::checked_scratch_index(((index - output_first) * 28_i64) + j); observed[__barry_index] = __barry_value; };
            }
        }
    }

    /// Evaluate a half-open model-correlation job span without reordering its internal reductions.
    pub fn correlation_span(&mut self, observed: &[f32], energies: &[f32], digits: i64, side: i64, screen: bool, first_warp: i64, observations: i64, first: i64, stop: i64, output_first: i64, minimum_amplitude: f32, maximum_amplitude: f32, scores: &mut [f32]) {
        let _index: i64 = 0_i64;
        let _j: i64 = 0_i64;
        let _mi: i64 = 0_i64;
        let _pi: i64 = 0_i64;
        let _phase: i64 = 0_i64;
        for index in first..stop {
            let mut observation: i64 = index;
            let mut model: i64 = 0_i64;
            let mut pattern: i64 = 0_i64;
            if !screen {
                model = { let __barry_left: i64 = index; let __barry_right: i64 = 1560_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
                let warp: i64 = { let __barry_left: i64 = { let __barry_left: i64 = index; let __barry_right: i64 = 1560_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }; let __barry_right: i64 = 120_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
                let digit: i64 = { let __barry_left: i64 = { let __barry_left: i64 = index; let __barry_right: i64 = 120_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }; let __barry_right: i64 = 20_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
                pattern = { let __barry_left: i64 = index; let __barry_right: i64 = 20_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
                observation = ((warp - first_warp) * digits) + digit;
                if (warp < first_warp) || (digit >= digits) || (observation >= observations) {
                    continue;
                }
            }
            let energy: f32 = energies[crate::numeric::checked_scratch_index(observation)];
            let mut norm: f32 = f32((0.0_f64) as f64);
            if screen {
                norm = f32_sqrt(barry_core__dn_max32(energy, f32((1e-09_f64) as f64)));
            }
            if screen {
                for j in 0_i64..28_i64 {
                    { let __barry_value = f32_div(observed[crate::numeric::checked_scratch_index((observation * 28_i64) + j)], norm); let __barry_index = crate::numeric::checked_scratch_index(j); self.observed[__barry_index] = __barry_value; };
                }
            }
            let mut best: f32 = f32((f64::INFINITY) as f64);
            if screen {
                best = f32((0.0_f64) as f64);
            }
            let mut models: i64 = 1_i64;
            let mut patterns: i64 = 1_i64;
            if screen {
                models = 4_i64;
                patterns = 20_i64;
            }
            for mi in 0_i64..models {
                let mut selected_model: i64 = model;
                if screen {
                    selected_model = 1_i64 + (mi * 3_i64);
                }
                for pi in 0_i64..patterns {
                    let mut selected_pattern: i64 = pattern;
                    if screen {
                        selected_pattern = pi;
                    }
                    #[cfg(all(target_arch = "aarch64", not(target_family = "wasm")))]
let __barry_digit_dots = unsafe {
let __barry_digit_phase_base: i64 = (((selected_model * 40_i64) + (side * 20_i64)) + selected_pattern) * 5_i64;
if screen { __barry_digit_phase_dots(&self.observed, 0_i64, asset_get_GRAY_UNIT_DIGITS, __barry_digit_phase_base) }
else { __barry_digit_phase_dots(observed, observation, asset_get_GRAY_DIGITS, __barry_digit_phase_base) }
};
for phase in 0_i64..5_i64 {
                        let offset: i64 = ((((selected_model * 40_i64) + (side * 20_i64)) + selected_pattern) * 5_i64) + phase;
                        let mut dot: f32 = f32((0.0_f64) as f64);
                        #[cfg(all(target_arch = "aarch64", not(target_family = "wasm")))]
{ dot = __barry_digit_dots[phase as usize]; }
#[cfg(not(all(target_arch = "aarch64", not(target_family = "wasm"))))]
{
for j in 0_i64..28_i64 {
                            let mut template: f32 = asset_get_GRAY_DIGITS(((offset * 28_i64) + j));
                            if screen {
                                template = asset_get_GRAY_UNIT_DIGITS(((offset * 28_i64) + j));
                            }
                            let mut value: f32 = observed[crate::numeric::checked_scratch_index(((observation * 28_i64) + j))];
                            if screen {
                                value = self.observed[crate::numeric::checked_scratch_index(j)];
                            }
                            dot = f32_add(dot, f32_mul(value, template));
                        }
}
                        if screen {
                            dot = barry_core__dn_max32(dot, f32((0.0_f64) as f64));
                            best = barry_core__dn_max32(best, f32_mul(dot, dot));
                        } else {
                            norm = asset_get_GRAY_DIGIT_NORM(offset);
                            let amplitude: f32 = f32_div(dot, norm);
                            let explained: f32 = f32_div(f32_mul(dot, dot), barry_core__dn_max32(f32_mul(norm, energy), f32((1e-12_f64) as f64)));
                            let mut cost: f32 = f32_add(f32_sub(f32((1.0_f64) as f64), explained), asset_get_GRAY_PHASE_PENALTY(phase));
                            if (amplitude < minimum_amplitude) || (amplitude > maximum_amplitude) || (dot <= f32((0.0_f64) as f64)) {
                                cost = f32((10.0_f64) as f64);
                            }
                            cost = f32_add(cost, asset_get_GRAY_WARP_PENALTY(first_warp + ({ let __barry_left: i64 = observation; let __barry_right: i64 = digits; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } })));
                            best = barry_core__dn_min32(best, cost);
                        }
                    }
                }
            }
            if screen {
                { let __barry_value = best; let __barry_index = crate::numeric::checked_scratch_index(observation - output_first); scores[__barry_index] = __barry_value; };
            } else {
                { let __barry_value = best; let __barry_index = crate::numeric::checked_scratch_index(((side * 18720_i64) + index) - output_first); scores[__barry_index] = __barry_value; };
            }
        }
    }

    /// Extract directional seed features over a half-open cell span using retained integer accumulators.
    pub(crate) fn seed_span(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, forward: bool, first_cell: i64, cols: i64, rows: i64, nx: i64, ny: i64, first: i64, stop: i64, output_first: i64, features: &mut [f64], changes: &mut [i64]) {
        let _index: i64 = 0_i64;
        let _sy: i64 = 0_i64;
        let _sx: i64 = 0_i64;
        for index in first..stop {
            let row: i64 = { let __barry_left: i64 = first_cell + index; let __barry_right: i64 = cols; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
            let col: i64 = { let __barry_left: i64 = first_cell + index; let __barry_right: i64 = cols; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            let _sample: i64;
            for sample in 0_i64..8_i64 {
                { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(sample); self.sum_x[__barry_index] = __barry_value; };
                { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(sample); self.sum_y[__barry_index] = __barry_value; };
            }
            let mut xx: i64 = 0_i64;
            let mut xy: i64 = 0_i64;
            let mut yy: i64 = 0_i64;
            for sy in 0_i64..ny {
                let mut y: i64 = 1_i64 + ({ let __barry_left: i64 = ((2_i64 * ((row * ny) + sy)) + 1_i64) * (height - 2_i64); let __barry_right: i64 = (2_i64 * rows) * ny; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } });
                if height >= ((2_i64 * rows) * ny) {
                    y = maximum(1_i64, minimum(height - 2_i64, { let __barry_left: i64 = ((2_i64 * ((row * ny) + sy)) + 1_i64) * height; let __barry_right: i64 = (2_i64 * rows) * ny; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }));
                }
                for sx in 0_i64..nx {
                    let mut x: i64 = 1_i64 + ({ let __barry_left: i64 = ((2_i64 * ((col * nx) + sx)) + 1_i64) * (width - 2_i64); let __barry_right: i64 = (2_i64 * cols) * nx; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } });
                    if width >= ((2_i64 * cols) * nx) {
                        x = maximum(1_i64, minimum(width - 2_i64, { let __barry_left: i64 = ((2_i64 * ((col * nx) + sx)) + 1_i64) * width; let __barry_right: i64 = (2_i64 * cols) * nx; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }));
                    }
                    let at: i64 = (y * stride) + x;
                    let mut gx: i64 = to_i64(&(pixels.get(at + 1_i64))) - to_i64(&(pixels.get(at - 1_i64)));
                    let mut gy: i64 = to_i64(&(pixels.get(at + stride))) - to_i64(&(pixels.get(at - stride)));
                    if forward {
                        gx = to_i64(&(pixels.get(at + 1_i64))) - to_i64(&(pixels.get(at)));
                        gy = to_i64(&(pixels.get(at + stride))) - to_i64(&(pixels.get(at)));
                    }
                    xx += gx * gx;
                    xy += gx * gy;
                    yy += gy * gy;
                    { let __barry_value = to_i64(&(to_i64(&(self.sum_x[crate::numeric::checked_scratch_index(sx)])))) + gx; let __barry_index = crate::numeric::checked_scratch_index(sx); self.sum_x[__barry_index] = __barry_value; };
                    { let __barry_value = to_i64(&(to_i64(&(self.sum_y[crate::numeric::checked_scratch_index(sy)])))) + gy; let __barry_index = crate::numeric::checked_scratch_index(sy); self.sum_y[__barry_index] = __barry_value; };
                }
            }
            { let __barry_value = to_f64(&(xx)); let __barry_index = crate::numeric::checked_scratch_index((index - output_first) * 3_i64); features[__barry_index] = __barry_value; };
            { let __barry_value = to_f64(&(xy)); let __barry_index = crate::numeric::checked_scratch_index(((index - output_first) * 3_i64) + 1_i64); features[__barry_index] = __barry_value; };
            { let __barry_value = to_f64(&(yy)); let __barry_index = crate::numeric::checked_scratch_index(((index - output_first) * 3_i64) + 2_i64); features[__barry_index] = __barry_value; };
            for axis in 0_i64..2_i64 {
                let mut previous: i64 = 0_i64;
                let mut transitions: i64 = 0_i64;
                let mut size: i64 = nx;
                let mut threshold: i64 = 3_i64 * ny;
                if axis == 1_i64 {
                    size = ny;
                    threshold = 3_i64 * nx;
                }
                for sample in 0_i64..size {
                    let mut value: i64 = to_i64(&(self.sum_x[crate::numeric::checked_scratch_index(sample)]));
                    if axis == 1_i64 {
                        value = to_i64(&(self.sum_y[crate::numeric::checked_scratch_index(sample)]));
                    }
                    let mut sign: i64 = 0_i64;
                    if value > threshold {
                        sign = 1_i64;
                    } else if value < (-threshold) {
                        sign = -1_i64;
                    }
                    if sign != 0_i64 {
                        if (previous != 0_i64) && (previous != sign) {
                            transitions += 1_i64;
                        }
                        previous = sign;
                    }
                }
                { let __barry_value = transitions; let __barry_index = crate::numeric::checked_scratch_index(((index - output_first) * 2_i64) + axis); changes[__barry_index] = __barry_value; };
            }
        }
    }

    /// Sample flank strips for a half-open track span, keeping invalid samples explicit.
    pub(crate) fn flank_span(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, left_x: f64, left_y: f64, delta_x: f64, delta_y: f64, positions: &[i64], first: i64, stop: i64, output_first: i64, values: &mut [f64], valid: &mut [i64]) {
        for track in first..stop {
            for offset in 0_i64..5_i64 {
                let mut shift: i64 = 0_i64;
                if offset == 1_i64 {
                    shift = -1_i64;
                } else if offset == 2_i64 {
                    shift = 1_i64;
                } else if offset == 3_i64 {
                    shift = -2_i64;
                } else if offset == 4_i64 {
                    shift = 2_i64;
                }
                for flank in 0_i64..2_i64 {
                    let mut distance: i64 = -2_i64;
                    if flank == 1_i64 {
                        distance = 1_i64;
                    }
                    let coordinate: f64 = (-0.025_f64) + (((1.05_f64 * to_f64(&(((positions[crate::numeric::checked_scratch_index(track)] + shift) + distance)))) as f64) / (255.0_f64 as f64));
                    let x: f64 = (left_x + (coordinate * delta_x)) - 0.5_f64;
                    let y: f64 = (left_y + (coordinate * delta_y)) - 0.5_f64;
                    let index: i64 = ((((track - output_first) * 5_i64) + offset) * 2_i64) + flank;
                    { let __barry_value = self.pixel(pixels.clone(), width, height, stride, x, y); let __barry_index = crate::numeric::checked_scratch_index(index); values[__barry_index] = __barry_value; };
                    { let __barry_value = to_i64(&(((x >= 0.0_f64) && (x <= to_f64(&((width - 1_i64)))) && (y >= 0.0_f64) && (y <= to_f64(&((height - 1_i64))))))); let __barry_index = crate::numeric::checked_scratch_index(index); valid[__barry_index] = __barry_value; };
                }
            }
        }
    }

    /// Accumulate three source moments over a half-open projective sampling span; false reports expiry.
    pub(crate) fn moment_span(&self, pixels: BarryGray, width: i64, height: i64, stride: i64, quad: &[f64], rows: i64, columns: i64, observed_only: bool, first: i64, stop: i64, moments: &mut [f64], deadline: f64) -> bool {
        let mut xx: f64 = 0.0_f64;
        let mut xy: f64 = 0.0_f64;
        let mut yy: f64 = 0.0_f64;
        let first_row: i64 = { let __barry_left: i64 = first; let __barry_right: i64 = columns; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
        let stop_row: i64 = { let __barry_left: i64 = (stop + columns) - 1_i64; let __barry_right: i64 = columns; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
        for row in first_row..stop_row {
            if perf_counter() >= deadline {
                return false;
            }
            if (width < 3_i64) || (height < 3_i64) {
                continue;
            }
            let mut v: f64 = 0.15_f64 + (to_f64(&(row)) * (((0.85_f64 - 0.15_f64) as f64) / (to_f64(&((rows - 1_i64))) as f64)));
            if row == (rows - 1_i64) {
                v = 0.85_f64;
            }
            let lx: f64 = quad[crate::numeric::checked_scratch_index(0_i64)] + (v * (quad[crate::numeric::checked_scratch_index(6_i64)] - quad[crate::numeric::checked_scratch_index(0_i64)]));
            let ly: f64 = quad[crate::numeric::checked_scratch_index(1_i64)] + (v * (quad[crate::numeric::checked_scratch_index(7_i64)] - quad[crate::numeric::checked_scratch_index(1_i64)]));
            let rx: f64 = quad[crate::numeric::checked_scratch_index(2_i64)] + (v * (quad[crate::numeric::checked_scratch_index(4_i64)] - quad[crate::numeric::checked_scratch_index(2_i64)]));
            let ry: f64 = quad[crate::numeric::checked_scratch_index(3_i64)] + (v * (quad[crate::numeric::checked_scratch_index(5_i64)] - quad[crate::numeric::checked_scratch_index(3_i64)]));
            for column in maximum(0_i64, first - (row * columns))..minimum(columns, stop - (row * columns)) {
                let mut u: f64 = 0.12_f64 + (to_f64(&(column)) * (((0.88_f64 - 0.12_f64) as f64) / (to_f64(&((columns - 1_i64))) as f64)));
                if column == (columns - 1_i64) {
                    u = 0.88_f64;
                }
                let mut x: i64 = to_i64(&((lx + (u * (rx - lx)))));
                let mut y: i64 = to_i64(&((ly + (u * (ry - ly)))));
                if observed_only {
                    if (x < 1_i64) || (x >= (width - 1_i64)) || (y < 1_i64) || (y >= (height - 1_i64)) {
                        continue;
                    }
                } else {
                    x = maximum(1_i64, minimum(width - 2_i64, x));
                    y = maximum(1_i64, minimum(height - 2_i64, y));
                }
                let gx: f64 = to_f64(&(pixels.get(((y * stride) + x) + 1_i64))) - to_f64(&(pixels.get(((y * stride) + x) - 1_i64)));
                let gy: f64 = to_f64(&(pixels.get(((y + 1_i64) * stride) + x))) - to_f64(&(pixels.get(((y - 1_i64) * stride) + x)));
                xx += gx * gx;
                xy += gx * gy;
                yy += gy * gy;
            }
        }
        if perf_counter() >= deadline {
            return false;
        }
        { let __barry_value = xx; let __barry_index = crate::numeric::checked_scratch_index(0_i64); moments[__barry_index] = __barry_value; };
        { let __barry_value = xy; let __barry_index = crate::numeric::checked_scratch_index(1_i64); moments[__barry_index] = __barry_value; };
        { let __barry_value = yy; let __barry_index = crate::numeric::checked_scratch_index(2_i64); moments[__barry_index] = __barry_value; };
        return true;
    }

    /// Extract thresholded runs for one evidence mode, retaining forward/reverse run and edge scratch.
    pub fn run_mode_span(&mut self, profile: &[f64], start: i64, n: i64, mode: i64, black_values: &[f64], white_values: &[f64], prefix: &[f64], low: f64, high: f64, window: i64, thresholds: &mut [f64], runs: &mut [f64], reverse_runs: &mut [f64], edges: &mut [f64], run_limit: i64, deadline: f64) -> bool {
        { let __barry_value = 0_i64; self.encoded_count = __barry_value; };
        { let __barry_value = false; self.encoded_first_black = __barry_value; };
        if (mode < 0_i64) || (mode >= 5_i64) || (n < 2_i64) || (n > 2048_i64) || (start < 0_i64) || ((profile.len() as i64) < (start + n)) || ((black_values.len() as i64) < n) || ((white_values.len() as i64) < n) || ((prefix.len() as i64) < n) || ((thresholds.len() as i64) < n) || ((runs.len() as i64) < run_limit) || ((reverse_runs.len() as i64) < run_limit) || ((edges.len() as i64) <= run_limit) || (window < 15_i64) || (window > 93_i64) || (({ let __barry_left: i64 = window; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) != 1_i64) {
            panic!("{}", "invalid run mode span".to_string());
        }
        let half: i64 = { let __barry_left: i64 = window; let __barry_right: i64 = 2_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
        let first_value: f64 = profile[crate::numeric::checked_scratch_index(start)];
        let last_value: f64 = profile[crate::numeric::checked_scratch_index((start + n) - 1_i64)];
        let _i: i64;
        for i in 0_i64..n {
            if (({ let __barry_left: i64 = i; let __barry_right: i64 = 256_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return false;
            }
            let black: f64 = black_values[crate::numeric::checked_scratch_index(i)];
            let white: f64 = white_values[crate::numeric::checked_scratch_index(i)];
            let mut threshold: f64 = (black + white) * 0.5_f64;
            if mode == 1_i64 {
                let upper_index: i64 = i + half;
                let lower_index: i64 = (i - half) - 1_i64;
                let mut upper: f64 = prefix[crate::numeric::checked_scratch_index(minimum(n - 1_i64, upper_index))];
                if upper_index >= n {
                    for _j in 0_i64..((upper_index - n) + 1_i64) {
                        upper += last_value;
                    }
                }
                let mut lower: f64 = 0.0_f64;
                if lower_index >= 0_i64 {
                    lower = prefix[crate::numeric::checked_scratch_index(lower_index)];
                } else {
                    for _j in 0_i64..i {
                        lower += first_value;
                    }
                }
                threshold = (((upper - lower) as f64) / (to_f64(&(window)) as f64)) - 3.0_f64;
            } else if mode == 2_i64 {
                threshold = (low + high) * 0.5_f64;
            } else if mode == 3_i64 {
                threshold = (black * 0.65_f64) + (white * 0.35_f64);
            } else if mode == 4_i64 {
                threshold = (black * 0.35_f64) + (white * 0.65_f64);
            }
            { let __barry_value = threshold; let __barry_index = crate::numeric::checked_scratch_index(i); thresholds[__barry_index] = __barry_value; };
        }
        let mut transitions: i64 = 0_i64;
        { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(0_i64); edges[__barry_index] = __barry_value; };
        let first_black: bool = profile[crate::numeric::checked_scratch_index(start)] < thresholds[crate::numeric::checked_scratch_index(0_i64)];
        { let __barry_value = first_black; self.encoded_first_black = __barry_value; };
        let mut previous: bool = first_black;
        for i in 1_i64..n {
            let current: bool = profile[crate::numeric::checked_scratch_index(start + i)] < thresholds[crate::numeric::checked_scratch_index(i)];
            if current != previous {
                transitions += 1_i64;
                if transitions >= run_limit {
                    break;
                }
                let before: f64 = profile[crate::numeric::checked_scratch_index((start + i) - 1_i64)] - thresholds[crate::numeric::checked_scratch_index(i - 1_i64)];
                let after: f64 = profile[crate::numeric::checked_scratch_index(start + i)] - thresholds[crate::numeric::checked_scratch_index(i)];
                { let __barry_value = to_f64(&((i - 1_i64))) + maximum(0.0_f64, minimum(1.0_f64, ((-before) as f64) / ((after - before) as f64))); let __barry_index = crate::numeric::checked_scratch_index(transitions); edges[__barry_index] = __barry_value; };
            }
            previous = current;
        }
        if (transitions >= 18_i64) && (transitions < run_limit) {
            let run_count: i64 = transitions + 1_i64;
            { let __barry_value = to_f64(&((n - 1_i64))); let __barry_index = crate::numeric::checked_scratch_index(run_count); edges[__barry_index] = __barry_value; };
            for i in 0_i64..run_count {
                let value: f64 = edges[crate::numeric::checked_scratch_index(i + 1_i64)] - edges[crate::numeric::checked_scratch_index(i)];
                { let __barry_value = value; let __barry_index = crate::numeric::checked_scratch_index(i); runs[__barry_index] = __barry_value; };
                { let __barry_value = value; let __barry_index = crate::numeric::checked_scratch_index((run_count - 1_i64) - i); reverse_runs[__barry_index] = __barry_value; };
            }
            { let __barry_value = run_count; self.encoded_count = __barry_value; };
        } else if transitions >= run_limit {
            self.encoded_count = run_limit + 1;
        }
        return perf_counter() < deadline;
    }
}

/// Sort the active count-element prefix in place; unused retained tail storage is not an input.
pub fn barry_core__pd_sort(values: &mut [f64], count: i64) {
if __barry_decoding_sort_prefix_supported(values, count) {
values[..count as usize].sort_unstable_by(|left, right| left.partial_cmp(right).expect("audited finite decoding sort"));
return;
}

    let mut root: i64 = ({ let __barry_left: i64 = count; let __barry_right: i64 = 2_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) - 1_i64;
    let mut end: i64 = count - 1_i64;
    while end > 0_i64 {
        let mut parent: i64;
        let mut value: f64;
        if root >= 0_i64 {
            parent = root;
            root -= 1_i64;
        } else {
            value = to_f64(&(values[crate::numeric::checked_scratch_index(0_i64)]));
            { let __barry_value = values[crate::numeric::checked_scratch_index(end)]; let __barry_index = crate::numeric::checked_scratch_index(0_i64); values[__barry_index] = __barry_value; };
            { let __barry_value = value; let __barry_index = crate::numeric::checked_scratch_index(end); values[__barry_index] = __barry_value; };
            end -= 1_i64;
            parent = 0_i64;
        }
        while ((parent * 2_i64) + 1_i64) <= end {
            let mut child: i64 = (parent * 2_i64) + 1_i64;
            if ((child + 1_i64) <= end) && (values[crate::numeric::checked_scratch_index(child)] < values[crate::numeric::checked_scratch_index(child + 1_i64)]) {
                child += 1_i64;
            }
            if values[crate::numeric::checked_scratch_index(parent)] >= values[crate::numeric::checked_scratch_index(child)] {
                break;
            }
            value = to_f64(&(values[crate::numeric::checked_scratch_index(parent)]));
            { let __barry_value = values[crate::numeric::checked_scratch_index(child)]; let __barry_index = crate::numeric::checked_scratch_index(parent); values[__barry_index] = __barry_value; };
            { let __barry_value = value; let __barry_index = crate::numeric::checked_scratch_index(child); values[__barry_index] = __barry_value; };
            parent = child;
        }
    }
}

/// Interpolate a quantile from an already ordered active prefix.
pub fn barry_core__stripe_percentile(ordered: &[f64], count: i64, quantile: f64) -> f64 {
    let position: f64 = to_f64(&((count - 1_i64))) * quantile;
    let lower: i64 = to_i64(&(position));
    let fraction: f64 = position - to_f64(&(lower));
    let a: f64 = to_f64(&(ordered[crate::numeric::checked_scratch_index(lower)]));
    let b: f64 = to_f64(&(ordered[crate::numeric::checked_scratch_index(minimum(lower + 1_i64, count - 1_i64))]));
    if fraction >= 0.5_f64 {
        return b - ((b - a) * (1.0_f64 - fraction));
    }
    return a + ((b - a) * fraction);
}

/// Sum a span in the fixed 128-element block reduction order.
pub fn barry_core__stripe_sum128(values: &[f64], start: i64, count: i64) -> f64 {
    let mut total: f64 = -0.0_f64;
    let mut i: i64;
    if count < 8_i64 {
        for i in 0_i64..count {
            total += to_f64(&(values[crate::numeric::checked_scratch_index(start + i)]));
        }
        return total;
    }
    let mut a: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(start)]));
    let mut b: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(start + 1_i64)]));
    let mut c: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(start + 2_i64)]));
    let mut d: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(start + 3_i64)]));
    let mut e: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(start + 4_i64)]));
    let mut f: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(start + 5_i64)]));
    let mut g: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(start + 6_i64)]));
    let mut h: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(start + 7_i64)]));
    let end: i64 = count - ({ let __barry_left: i64 = count; let __barry_right: i64 = 8_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } });
    i = 8_i64;
    while i < end {
        a += to_f64(&(values[crate::numeric::checked_scratch_index(start + i)]));
        b += to_f64(&(values[crate::numeric::checked_scratch_index((start + i) + 1_i64)]));
        c += to_f64(&(values[crate::numeric::checked_scratch_index((start + i) + 2_i64)]));
        d += to_f64(&(values[crate::numeric::checked_scratch_index((start + i) + 3_i64)]));
        e += to_f64(&(values[crate::numeric::checked_scratch_index((start + i) + 4_i64)]));
        f += to_f64(&(values[crate::numeric::checked_scratch_index((start + i) + 5_i64)]));
        g += to_f64(&(values[crate::numeric::checked_scratch_index((start + i) + 6_i64)]));
        h += to_f64(&(values[crate::numeric::checked_scratch_index((start + i) + 7_i64)]));
        i += 8_i64;
    }
    total = ((a + b) + (c + d)) + ((e + f) + (g + h));
    while i < count {
        total += to_f64(&(values[crate::numeric::checked_scratch_index(start + i)]));
        i += 1_i64;
    }
    return total;
}

/// Decoder numerical facade owning retained lanes/waves and one bound execution client.
#[derive(Debug)]
pub struct DecodeNumerics {
    /// Current per-call format admission set.
    pub(crate) requested: SymbologySet,
    pub(crate) retail_subtypes: EanUpcSubtypeSet,
    pub(crate) qr_subtypes: QrSubtypeSet,
    pub(crate) itf_options: ItfOptions,
    /// Bound execution client; None before owner binding.
    pub(crate) __barry_execution: Option<ExecutionClient>,
    /// Reusable numerical lane confined to the calling owner.
    pub lane: DecodeNumericalLane,
    /// Reusable sorted/prefix evidence banks.
    pub evidence_preparation: DecodeEvidencePreparation,
    /// Reusable pattern decoder lane confined to the calling owner.
    pub pattern_lane: DecodePatternLane,
    /// Retained 50-leaf pattern wave.
    pub wave: DecodeRunWave,
    /// Whether a pattern wave is currently active and borrowing its inputs.
    pub active: bool,
    /// Whether this backend has been closed; recognition after close panics.
    pub closed: bool,
    /// Reusable QR frontend confined to the calling owner.
    pub matrix_lane: QRFrontend,
    /// Reusable Data Matrix frontend confined to the calling owner.
    pub datamatrix_lane: DataMatrixFrontend,
    /// Retained 128-job matrix wave.
    pub matrix_wave: MatrixJobWave,
    /// Whether matrix jobs are active and their frame borrow must be retained.
    pub matrix_active: bool,
}

impl DecodeNumerics {
    /// Replace admission formats while numerical mutation is allowed, before a wave begins.
    pub(crate) fn set_symbologies(&mut self, requested: SymbologySet, retail_subtypes: EanUpcSubtypeSet,
        itf_options: ItfOptions) {
        self.require_open();
        self.requested = requested;
        self.retail_subtypes = retail_subtypes;
        self.itf_options = itf_options;
        self.pattern_lane.itf.set_options(itf_options);
        if let Some(execution) = self.__barry_execution.as_mut() {
            execution.set_symbologies(requested);
        }
    }

    /// Set exact QR admission for the caller lane and every subsequent matrix wave.
    pub(crate) fn set_qr_subtypes(&mut self, subtypes: QrSubtypeSet) {
        self.require_open();
        if let Some(execution) = self.__barry_execution.as_ref() {
            execution.require_local_numerics();
        }
        self.qr_subtypes = subtypes;
        self.matrix_lane.set_subtypes(subtypes);
        self.matrix_wave.qr_subtypes = subtypes;
    }

    /// Allocate caller lanes and bounded pattern/matrix waves.
    /// Execution remains unbound until an owner attaches; the new backend is open with no active wave.
    pub fn new(records: &mut RecordPool) -> Self {
        Self {
            requested: SymbologySet::ALL,
            retail_subtypes: EanUpcSubtypeSet::ALL,
            qr_subtypes: QrSubtypeSet::ALL,
            itf_options: ItfOptions::default(),
            __barry_execution: None,
            lane: DecodeNumericalLane::new(),
            evidence_preparation: DecodeEvidencePreparation::new(),
            pattern_lane: DecodePatternLane::new(),
            wave: DecodeRunWave::new(records),
            active: false,
            closed: false,
            matrix_lane: QRFrontend::new(records),
            datamatrix_lane: DataMatrixFrontend::new(records),
            matrix_wave: MatrixJobWave::new(records),
            matrix_active: false,
        }
    }

    /// Panic after close (and, for execution state, after a fatal failure).
    pub fn require_open(&self) {
        if self.closed {
            panic!("{}", "decoding numerical backend is closed".to_string());
        }
        if self.active || self.matrix_active {
            panic!("{}", "numerical mutation during an active decoding wave".to_string());
        }
    }

    /// Validate positive pixel dimensions, byte stride and accessible final-row bytes before execution.
    pub(crate) fn require_image(&self, pixels: BarryGray, width: i64, height: i64, stride: i64) {
        if (width < 1_i64) || (height < 1_i64) || (stride < width) || ((pixels.len() as i64) < (((height - 1_i64) * stride) + width)) {
            panic!("{}", "invalid borrowed grayscale image".to_string());
        }
    }

    /// Score valid recovery samples using retained ordering and left/right validity scratch.
    pub fn recovery_scores(&mut self, values: &[f64], valid: &[i64], dx: f64, dy: f64, valid_left: &mut [i64], valid_right: &mut [i64], ordered: &mut [f64], scores: &mut [f64], deadline: f64) -> bool {
        self.require_open();
        if ((values.len() as i64) < 32768_i64) || ((valid.len() as i64) < 32768_i64) || ((valid_left.len() as i64) < 128_i64) || ((valid_right.len() as i64) < 128_i64) || ((ordered.len() as i64) < 256_i64) || ((scores.len() as i64) < 128_i64) {
            panic!("{}", "invalid recovery scoring buffers".to_string());
        }
        let _column: i64;
        let _row: i64;
        for row in 0_i64..128_i64 {
            { let __barry_value = 256_i64; let __barry_index = crate::numeric::checked_scratch_index(row); valid_left[__barry_index] = __barry_value; };
            { let __barry_value = -1_i64; let __barry_index = crate::numeric::checked_scratch_index(row); valid_right[__barry_index] = __barry_value; };
            for column in 0_i64..256_i64 {
                if to_i64(&(valid[crate::numeric::checked_scratch_index((row * 256_i64) + column)])) != 0_i64 {
                    { let __barry_value = to_i64(&(minimum(to_i64(&(valid_left[crate::numeric::checked_scratch_index(row)])), column))); let __barry_index = crate::numeric::checked_scratch_index(row); valid_left[__barry_index] = __barry_value; };
                    { let __barry_value = to_i64(&(column)); let __barry_index = crate::numeric::checked_scratch_index(row); valid_right[__barry_index] = __barry_value; };
                }
            }
        }
        for row in 0_i64..128_i64 {
            if (({ let __barry_left: i64 = row; let __barry_right: i64 = 16_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return false;
            }
            let mut gradient: f64;
            for column in 0_i64..127_i64 {
                gradient = ((to_f64(&(values[crate::numeric::checked_scratch_index(((row * 256_i64) + column) + 65_i64)])) - to_f64(&(values[crate::numeric::checked_scratch_index(((row * 256_i64) + column) + 64_i64)]))) as f64) / (dx as f64);
                { let __barry_value = gradient * gradient; let __barry_index = crate::numeric::checked_scratch_index(column); ordered[__barry_index] = __barry_value; };
            }
            let xx: f64 = ({ let __barry_arg_1 = 0_i64; let __barry_arg_2 = 127_i64; barry_core__stripe_sum128(&*ordered, __barry_arg_1, __barry_arg_2) } as f64) / (127.0_f64 as f64);
            for column in 0_i64..128_i64 {
                if row == 0_i64 {
                    gradient = to_f64(&(values[crate::numeric::checked_scratch_index((256_i64 + column) + 64_i64)])) - to_f64(&(values[crate::numeric::checked_scratch_index(column + 64_i64)]));
                } else if row == 127_i64 {
                    gradient = to_f64(&(values[crate::numeric::checked_scratch_index(((row * 256_i64) + column) + 64_i64)])) - to_f64(&(values[crate::numeric::checked_scratch_index((((row - 1_i64) * 256_i64) + column) + 64_i64)]));
                } else {
                    gradient = ((to_f64(&(values[crate::numeric::checked_scratch_index((((row + 1_i64) * 256_i64) + column) + 64_i64)])) - to_f64(&(values[crate::numeric::checked_scratch_index((((row - 1_i64) * 256_i64) + column) + 64_i64)]))) as f64) / (2.0_f64 as f64);
                }
                gradient /= dy;
                { let __barry_value = gradient * gradient; let __barry_index = crate::numeric::checked_scratch_index(column); ordered[__barry_index] = __barry_value; };
            }
            let yy: f64 = ({ let __barry_arg_1 = 0_i64; let __barry_arg_2 = 128_i64; barry_core__stripe_sum128(&*ordered, __barry_arg_1, __barry_arg_2) } as f64) / (128.0_f64 as f64);
            let coherence: f64 = maximum(0.0_f64, ((xx - yy) as f64) / (maximum(xx + yy, 1e-09_f64) as f64));
            for column in 0_i64..128_i64 {
                { let __barry_value = values[crate::numeric::checked_scratch_index(((row * 256_i64) + column) + 64_i64)]; let __barry_index = crate::numeric::checked_scratch_index(column); ordered[__barry_index] = __barry_value; };
            }
            { let __barry_arg_1 = 128_i64; barry_core__pd_sort(&mut *ordered, __barry_arg_1) };
            let low: f64 = { let __barry_arg_1 = 128_i64; let __barry_arg_2 = 0.1_f64; barry_core__stripe_percentile(&*ordered, __barry_arg_1, __barry_arg_2) };
            let high: f64 = { let __barry_arg_1 = 128_i64; let __barry_arg_2 = 0.9_f64; barry_core__stripe_percentile(&*ordered, __barry_arg_1, __barry_arg_2) };
            let threshold: f64 = (low + high) * 0.5_f64;
            let mut transitions: i64 = 0_i64;
            let mut previous: bool = to_f64(&(values[crate::numeric::checked_scratch_index((row * 256_i64) + 64_i64)])) < threshold;
            for column in 65_i64..192_i64 {
                let dark: bool = to_f64(&(values[crate::numeric::checked_scratch_index((row * 256_i64) + column)])) < threshold;
                if dark != previous {
                    transitions += 1_i64;
                }
                previous = dark;
            }
            let mut score: f64 = (sqrt(xx) * (coherence * coherence)) * minimum(1.0_f64, (to_f64(&(transitions)) as f64) / (20.0_f64 as f64));
            let valid_count: i64 = maximum(0_i64, (minimum(191_i64, to_i64(&(valid_right[crate::numeric::checked_scratch_index(row)]))) - maximum(64_i64, to_i64(&(valid_left[crate::numeric::checked_scratch_index(row)])))) + 1_i64);
            if ((high - low) < 12.0_f64) || (((to_f64(&(valid_count)) as f64) / (128.0_f64 as f64)) < 0.98_f64) {
                score = 0.0_f64;
            }
            { let __barry_value = score; let __barry_index = crate::numeric::checked_scratch_index(row); scores[__barry_index] = __barry_value; };
        }
        return true;
    }

    /// Sample pixel-space row origins/deltas into values and validity flags.
    /// Widths/heights are pixels and stride is bytes; outputs are row-major.
    /// Validated buffers must remain borrowed until dispatch drains.
    pub(crate) fn sample_rows(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, origins: &[f64], deltas: &[f64], rows: i64, columns: i64, values: &mut [f64], valid: &mut [i64], deadline: f64) -> bool { self.require_open(); self.__barry_execution.as_mut().expect("decoding execution is unbound").sample_rows(&mut self.lane, pixels, width, height, stride, origins, deltas, rows, columns, values, valid, deadline) }

    /// Compute source sample moments in fixed tiles, then fold partials in order.
    /// Only completed dispatch publishes the final three moments; expiry is reported false.
    pub(crate) fn source_moments(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, quad: &[f64], rows: i64, columns: i64, observed_only: bool, moments: &mut [f64], deadline: f64) -> bool { self.require_open(); self.__barry_execution.as_mut().expect("decoding execution is unbound").source_moments(&mut self.lane, pixels, width, height, stride, quad, rows, columns, observed_only, moments, deadline) }

    /// Prepare five threshold/run evidence records from one profile span.
    /// The retained preparation scratch and record borrows cannot be mutated by another wave.
    pub fn run_evidence(&mut self, records: &RecordPool, profile: &[f64], count: i64, nominal_count: i64, start: i64, stop: i64, inputs: RunInputSlots, deadline: f64) -> bool {
        self.require_open();
        let run_limit = pattern_run_limit(FAMILY_ITF, self.requested, self.itf_options);
        self.__barry_execution.as_mut().expect("decoding execution is unbound").run_evidence(
            records, &mut self.lane, &mut self.evidence_preparation, profile, count, nominal_count,
            start, stop, inputs, run_limit, deadline)
    }

    /// Populate candidate guard starts and widths for the requested profile count/position layout.
    pub fn guard_layout(&mut self, count: i64, first: i64, positions: i64, starts: &mut [f64], widths: &mut [f64]) {
        self.require_open();
        if (count < 1_i64) || (count > 2048_i64) || (first < 0_i64) || (positions < 0_i64) || ((first + positions) > 1024_i64) || ((starts.len() as i64) < (36_i64 * positions)) || ((widths.len() as i64) < (36_i64 * positions)) {
            panic!("{}", "invalid guard grid layout".to_string());
        }
        let _pi: i64 = 0_i64;
        let _wi: i64 = 0_i64;
        let scale: f64 = to_f64(&((count - 1_i64)));
        let mut width: f64 = to_f64(&(asset_get_GRAY_WIDTH_FACTORS(0_i64))) * scale;
        for pi in 0_i64..positions {
            { let __barry_value = to_f64(&(asset_get_GRAY_POSITIONS(first + pi))) * scale; let __barry_index = crate::numeric::checked_scratch_index(pi); starts[__barry_index] = __barry_value; };
            { let __barry_value = width; let __barry_index = crate::numeric::checked_scratch_index(pi); widths[__barry_index] = __barry_value; };
        }
        for wi in 1_i64..36_i64 {
            width = to_f64(&(asset_get_GRAY_WIDTH_FACTORS(wi))) * scale;
            for pi in 0_i64..positions {
                let index: i64 = (wi * positions) + pi;
                { let __barry_value = starts[crate::numeric::checked_scratch_index(pi)]; let __barry_index = crate::numeric::checked_scratch_index(index); starts[__barry_index] = __barry_value; };
                { let __barry_value = width; let __barry_index = crate::numeric::checked_scratch_index(index); widths[__barry_index] = __barry_value; };
            }
        }
    }

    /// Evaluate guard positions/widths against the supplied profile into errors and amplitudes.
    /// Profile coordinates are sample units; output spans belong to the caller until dispatch returns.
    pub fn guard_scores(&mut self, profile: &[f64], count: i64, kind: i64, positions: &[f64], widths: &[f64], candidates: i64, minimum_amplitude: f64, maximum_amplitude: f64, errors: &mut [f64], amplitudes: &mut [f64], deadline: f64) -> bool { self.require_open(); self.__barry_execution.as_mut().expect("decoding execution is unbound").guard_scores(&mut self.lane, profile, count, kind, positions, widths, candidates, minimum_amplitude, maximum_amplitude, errors, amplitudes, deadline) }

    /// Compact candidate guards subject to maximum_error while retaining corresponding amplitudes
    /// and geometry. Returns the surviving count, or the algorithm's deadline sentinel.
    pub fn guard_candidates(&mut self, scores: &mut [f64], amplitudes: &mut [f64], positions: &mut [f64], widths: &mut [f64], count: i64, maximum_error: f64, deadline: f64) -> i64 { self.require_open(); self.__barry_execution.as_mut().expect("decoding execution is unbound").guard_candidates(scores, amplitudes, positions, widths, count, maximum_error, deadline) }

    /// Select bounded guard hypotheses from aligned error/amplitude/position/width inputs.
    pub fn guard_select(&mut self, errors: &[f64], amplitudes: &[f64], positions: &[f64], widths: &[f64], indices: &[i64], count: i64, maximum_error: f64, guards: &mut [f64], offset: i64, limit: i64) -> i64 {
    self.require_open();
    self.__barry_execution.as_ref().expect("decoding execution is unbound").require_local_numerics();
    assert!((0..=36864).contains(&count) && offset >= 0 && (1..=64).contains(&limit) && !maximum_error.is_nan(), "invalid guard selection layout");
    assert!(errors.len() as i64 >= count && amplitudes.len() as i64 >= count && positions.len() as i64 >= count
        && widths.len() as i64 >= count && indices.len() as i64 >= count.min(2048)
        && offset <= guards.len() as i64 - 4 * limit, "invalid guard selection capacity");

        self.require_open();
        return { let __barry_arg_5 = count; let __barry_arg_6 = maximum_error; let __barry_arg_8 = offset; let __barry_arg_9 = limit; barry_core__dn_guard_select(&*errors, &*amplitudes, &*positions, &*widths, &*indices, __barry_arg_5, __barry_arg_6, &mut *guards, __barry_arg_8, __barry_arg_9) };
    }

    /// Produce 28-sample binary32 digit observations and energies for selected warps.
    /// Digits are four or six per side; warp hypotheses occupy the fixed 13-warp layout.
    pub fn digit_observations(&mut self, profile: &[f64], count: i64, envelope: &[f64], envelope_offset: i64, side: i64, digits: i64, first_warp: i64, warp_count: i64, observed: &mut [f32], energies: &mut [f32], deadline: f64) -> bool { self.require_open(); self.__barry_execution.as_mut().expect("decoding execution is unbound").digit_observations(&mut self.lane, profile, count, envelope, envelope_offset, side, digits, first_warp, warp_count, observed, energies, deadline) }

    /// Correlate observations against retained digit models, preserving per-model reduction order.
    /// Screen mode emits observation scores; full mode writes the fixed model-cost layout.
    pub fn digit_correlations(&mut self, observed: &[f32], energies: &[f32], observations: i64, digits: i64, side: i64, screen: bool, first_warp: i64, minimum_amplitude: f64, maximum_amplitude: f64, scores: &mut [f32], deadline: f64) -> bool { self.require_open(); self.__barry_execution.as_mut().expect("decoding execution is unbound").digit_correlations(&mut self.lane, observed, energies, observations, digits, side, screen, first_warp, minimum_amplitude, maximum_amplitude, scores, deadline) }

    /// Sample directional seed-cell features and intensity changes into caller-provided outputs.
    pub(crate) fn seed_features(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, forward: bool, first_cell: i64, cell_count: i64, cols: i64, rows: i64, nx: i64, ny: i64, features: &mut [f64], changes: &mut [i64], deadline: f64) -> bool { self.require_open(); self.__barry_execution.as_mut().expect("decoding execution is unbound").seed_features(&mut self.lane, pixels, width, height, stride, forward, first_cell, cell_count, cols, rows, nx, ny, features, changes, deadline) }

    /// Sample both flanks for up to 128 tracks, retaining per-sample validity separately.
    pub(crate) fn height_flanks(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, left_x: f64, left_y: f64, delta_x: f64, delta_y: f64, positions: &[i64], tracks: i64, values: &mut [f64], valid: &mut [i64], deadline: f64) -> bool { self.require_open(); self.__barry_execution.as_mut().expect("decoding execution is unbound").height_flanks(&mut self.lane, pixels, width, height, stride, left_x, left_y, delta_x, delta_y, positions, tracks, values, valid, deadline) }

    /// Reduce model costs into per-digit/family minima, respecting side and reverse ordering.
    pub fn digit_minima(&mut self, costs: &[f32], reverse: bool, side: i64, model: i64, digits: i64, families: i64, minima: &mut [f32], offset: i64) {
        self.require_open();
        if (side < 0_i64) || (side > 1_i64) || (model < 0_i64) || (model >= 12_i64) || ((digits != 4_i64) && (digits != 6_i64)) || ((families != 1_i64) && (families != 2_i64)) || ((side == 1_i64) && (families != 1_i64)) || (offset < 0_i64) || ((costs.len() as i64) < 37440_i64) || ((minima.len() as i64) < (offset + ((13_i64 * digits) * families))) {
            panic!("{}", "invalid digit minima layout".to_string());
        }
        let mut source_side: i64 = side;
        if reverse {
            source_side = 1_i64 - side;
        }
        for warp in 0_i64..13_i64 {
            for digit in 0_i64..digits {
                let mut source_digit: i64 = digit;
                if reverse {
                    source_digit = (digits - 1_i64) - digit;
                }
                let base: i64 = (source_side * 18720_i64) + (((((model * 13_i64) + warp) * 6_i64) + source_digit) * 20_i64);
                for family in 0_i64..families {
                    let mut best: f32 = f32((f64::INFINITY) as f64);
                    for pattern in 0_i64..10_i64 {
                        let mut source_pattern: i64 = (family * 10_i64) + pattern;
                        if reverse {
                            if side == 0_i64 {
                                source_pattern = { let __barry_left: i64 = source_pattern + 10_i64; let __barry_right: i64 = 20_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
                            } else {
                                source_pattern = source_pattern + 10_i64;
                            }
                        }
                        let cost: f32 = f32((to_f64(&(costs[crate::numeric::checked_scratch_index(base + source_pattern)]))) as f64);
                        best = barry_core__dn_min32(best, cost);
                    }
                    { let __barry_value = best; let __barry_index = crate::numeric::checked_scratch_index((offset + (((warp * digits) + digit) * families)) + family); minima[__barry_index] = __barry_value; };
                }
            }
        }
    }

    /// Select a warp from digit minima under the requested family/parity layout.
    pub fn reading_warp(&mut self, minima: &[f32], offset: i64, digits: i64, families: i64, parity: i64) -> i64 {
    self.require_open();
    self.__barry_execution.as_ref().expect("decoding execution is unbound").require_local_numerics();
    assert!((digits == 4 || digits == 6) && (families == 1 || families == 2) && parity >= 0 && parity < (1_i64 << digits) && offset >= 0, "invalid gray reading layout");
    assert!(offset <= minima.len() as i64 - (13 * digits * families), "invalid gray reading capacity");

        self.require_open();
        if ((digits != 4_i64) && (digits != 6_i64)) || ((families != 1_i64) && (families != 2_i64)) || (parity < 0_i64) || (parity >= (1_i64 << digits)) || (offset < 0_i64) || (offset > (minima.len() as i64 - ((13_i64 * digits) * families))) {
            panic!("{}", "invalid reading warp layout".to_string());
        }
        let _warp: i64 = 0_i64;
        let _digit: i64 = 0_i64;
        let mut family: i64 = 0_i64;
        let mut chosen: i64 = 0_i64;
        let mut best: f32 = f32((f64::INFINITY) as f64);
        let mut total: f32 = f32((0.0_f64) as f64);
        for warp in 0_i64..13_i64 {
            total = f32((0.0_f64) as f64);
            for digit in 0_i64..digits {
                family = 0_i64;
                if families == 2_i64 {
                    family = (parity >> digit) & 1_i64;
                }
                total = f32_add(total, f32((to_f64(&(minima[crate::numeric::checked_scratch_index((offset + (((warp * digits) + digit) * families)) + family)]))) as f64));
            }
            if total < best {
                best = total;
                chosen = warp;
            }
        }
        return chosen;
    }

    /// Retain best and second digit alternatives/costs for one model, side, warp and parity.
    pub fn reading_digits(&mut self, costs: &[f32], reverse: bool, side: i64, model: i64, warp: i64, digits: i64, parity: i64, best_digits: &mut [i64], second_digits: &mut [i64], best_costs: &mut [f32], second_costs: &mut [f32], offset: i64) {
    self.require_open();
    self.__barry_execution.as_ref().expect("decoding execution is unbound").require_local_numerics();
    assert!(side >= 0 && side <= 1 && model >= 0 && model < 12 && warp >= 0 && warp < 13 && (digits == 4 || digits == 6) && parity >= 0 && parity < (1_i64 << digits) && (side == 0 || parity == 0) && offset >= 0, "invalid gray reading layout");
    assert!(costs.len() as i64 >= 37440 && offset <= best_digits.len() as i64 - (digits) && offset <= second_digits.len() as i64 - (digits) && offset <= best_costs.len() as i64 - (digits) && offset <= second_costs.len() as i64 - (digits), "invalid gray reading capacity");

        self.require_open();
        if (side < 0_i64) || (side > 1_i64) || (model < 0_i64) || (model >= 12_i64) || (warp < 0_i64) || (warp >= 13_i64) || ((digits != 4_i64) && (digits != 6_i64)) || (parity < 0_i64) || (parity >= (1_i64 << digits)) || ((side == 1_i64) && (parity != 0_i64)) || (offset < 0_i64) || ((costs.len() as i64) < 37440_i64) || (offset > (best_digits.len() as i64 - digits)) || (offset > (second_digits.len() as i64 - digits)) || (offset > (best_costs.len() as i64 - digits)) || (offset > (second_costs.len() as i64 - digits)) {
            panic!("{}", "invalid reading digit layout".to_string());
        }
        let _digit: i64 = 0_i64;
        let _pattern: i64 = 0_i64;
        let mut source_side: i64 = side;
        let mut source_digit: i64 = 0_i64;
        let mut family: i64 = 0_i64;
        let mut base: i64 = 0_i64;
        let mut first_digit: i64 = 0_i64;
        let mut second_digit: i64 = 0_i64;
        let mut first: f32 = f32((f64::INFINITY) as f64);
        let mut second: f32 = f32((f64::INFINITY) as f64);
        let mut cost: f32 = f32((0.0_f64) as f64);
        if reverse {
            source_side = 1_i64 - side;
        }
        for digit in 0_i64..digits {
            family = (parity >> digit) & 1_i64;
            source_digit = digit;
            if reverse {
                source_digit = (digits - 1_i64) - digit;
                if side == 0_i64 {
                    family = 1_i64 - family;
                } else {
                    family = 1_i64;
                }
            }
            base = ((source_side * 18720_i64) + (((((model * 13_i64) + warp) * 6_i64) + source_digit) * 20_i64)) + (family * 10_i64);
            first = f32((f64::INFINITY) as f64);
            second = f32((f64::INFINITY) as f64);
            first_digit = 0_i64;
            second_digit = 0_i64;
            for pattern in 0_i64..10_i64 {
                cost = f32((to_f64(&(costs[crate::numeric::checked_scratch_index(base + pattern)]))) as f64);
                if cost < first {
                    second = first;
                    second_digit = first_digit;
                    first = cost;
                    first_digit = pattern;
                } else if cost < second {
                    second = cost;
                    second_digit = pattern;
                }
            }
            { let __barry_value = first_digit; let __barry_index = crate::numeric::checked_scratch_index(offset + digit); best_digits[__barry_index] = __barry_value; };
            { let __barry_value = second_digit; let __barry_index = crate::numeric::checked_scratch_index(offset + digit); second_digits[__barry_index] = __barry_value; };
            { let __barry_value = first; let __barry_index = crate::numeric::checked_scratch_index(offset + digit); best_costs[__barry_index] = __barry_value; };
            { let __barry_value = second; let __barry_index = crate::numeric::checked_scratch_index(offset + digit); second_costs[__barry_index] = __barry_value; };
        }
    }

    /// Summarize best/runner-up digit costs into caller-provided binary32 statistic slots.
    pub fn reading_stats(&mut self, best_costs: &[f32], second_costs: &[f32], count: i64, stats: &mut [f32]) {
    self.require_open();
    self.__barry_execution.as_ref().expect("decoding execution is unbound").require_local_numerics();
    assert!(count == 6 || count == 8 || count == 12, "invalid gray reading layout");
    assert!(best_costs.len() as i64 >= count && second_costs.len() as i64 >= count && stats.len() as i64 >= 3, "invalid gray reading capacity");

        self.require_open();
        if ((count != 6_i64) && (count != 8_i64) && (count != 12_i64)) || ((best_costs.len() as i64) < count) || ((second_costs.len() as i64) < count) || ((stats.len() as i64) < 3_i64) {
            panic!("{}", "invalid reading statistics layout".to_string());
        }
        let _digit: i64 = 0_i64;
        let mut strong: i64 = 0_i64;
        let mut total: f32 = f32((0.0_f64) as f64);
        let mut worst: f32 = f32((0.0_f64) as f64);
        let mut cost: f32 = f32((0.0_f64) as f64);
        let mut margin: f32 = f32((0.0_f64) as f64);
        if count == 6_i64 {
            for digit in 0_i64..6_i64 {
                total = f32_add(total, f32((to_f64(&(best_costs[crate::numeric::checked_scratch_index(digit)]))) as f64));
            }
        } else {
            total = f32_add(f32_add(f32_add(f32((to_f64(&(best_costs[crate::numeric::checked_scratch_index(0_i64)]))) as f64), f32((to_f64(&(best_costs[crate::numeric::checked_scratch_index(1_i64)]))) as f64)), f32_add(f32((to_f64(&(best_costs[crate::numeric::checked_scratch_index(2_i64)]))) as f64), f32((to_f64(&(best_costs[crate::numeric::checked_scratch_index(3_i64)]))) as f64))), f32_add(f32_add(f32((to_f64(&(best_costs[crate::numeric::checked_scratch_index(4_i64)]))) as f64), f32((to_f64(&(best_costs[crate::numeric::checked_scratch_index(5_i64)]))) as f64)), f32_add(f32((to_f64(&(best_costs[crate::numeric::checked_scratch_index(6_i64)]))) as f64), f32((to_f64(&(best_costs[crate::numeric::checked_scratch_index(7_i64)]))) as f64))));
            for digit in 8_i64..count {
                total = f32_add(total, f32((to_f64(&(best_costs[crate::numeric::checked_scratch_index(digit)]))) as f64));
            }
        }
        for digit in 0_i64..count {
            cost = f32((to_f64(&(best_costs[crate::numeric::checked_scratch_index(digit)]))) as f64);
            worst = barry_core__dn_max32(worst, cost);
            margin = f32_sub(f32((to_f64(&(second_costs[crate::numeric::checked_scratch_index(digit)]))) as f64), cost);
            if margin >= f32((0.015_f64) as f64) {
                strong += 1_i64;
            }
        }
        { let __barry_value = f32_div(total, f32((to_f64(&(count))) as f64)); let __barry_index = crate::numeric::checked_scratch_index(0_i64); stats[__barry_index] = __barry_value; };
        { let __barry_value = worst; let __barry_index = crate::numeric::checked_scratch_index(1_i64); stats[__barry_index] = __barry_value; };
        { let __barry_value = f32((to_f64(&(strong))) as f64); let __barry_index = crate::numeric::checked_scratch_index(2_i64); stats[__barry_index] = __barry_value; };
    }

    /// Advance active height tracks one signed pixel step using flank contrast/validity evidence.
    pub fn height_step(&mut self, positions: &mut [i64], ends: &mut [i64], minimum_contrast: &[f64], flank_values: &[f64], flank_valid: &[i64], tracks: i64, row: i64, step: i64) -> bool {
        self.require_open();
        if (tracks < 0_i64) || (tracks > 128_i64) || (row < 1_i64) || ((step != (-1_i64)) && (step != 1_i64)) || ((positions.len() as i64) < tracks) || ((ends.len() as i64) < tracks) || ((minimum_contrast.len() as i64) < tracks) || ((flank_values.len() as i64) < (tracks * 10_i64)) || ((flank_valid.len() as i64) < (tracks * 10_i64)) {
            panic!("{}", "invalid height step layout".to_string());
        }
        let mut any_live: bool = false;
        for i in 0_i64..tracks {
            let mut last_tick: i64 = to_i64(&(ends[crate::numeric::checked_scratch_index(i)]));
            let mut observed_end: bool = (last_tick * step) >= 0_i64;
            if !observed_end {
                last_tick = (-last_tick) - step;
            }
            if last_tick != (step * (row - 1_i64)) {
                continue;
            }
            let position: i64 = to_i64(&(positions[crate::numeric::checked_scratch_index(i)]));
            let mut choice: i64 = 0_i64;
            let mut found: bool = false;
            let mut best_contrast: f64 = to_f64(&(minimum_contrast[crate::numeric::checked_scratch_index(i)]));
            for offset in 0_i64..5_i64 {
                let mut delta: i64 = 0_i64;
                if offset == 1_i64 {
                    delta = -1_i64;
                } else if offset == 2_i64 {
                    delta = 1_i64;
                } else if offset == 3_i64 {
                    delta = -2_i64;
                } else if offset == 4_i64 {
                    delta = 2_i64;
                }
                let candidate: i64 = position + delta;
                let flank: i64 = (i * 10_i64) + (offset * 2_i64);
                let light: f64 = to_f64(&(flank_values[crate::numeric::checked_scratch_index(flank)]));
                let dark: f64 = to_f64(&(flank_values[crate::numeric::checked_scratch_index(flank + 1_i64)]));
                let observed: bool = (to_i64(&(flank_valid[crate::numeric::checked_scratch_index(flank)])) != 0_i64) && (to_i64(&(flank_valid[crate::numeric::checked_scratch_index(flank + 1_i64)])) != 0_i64);
                if offset == 0_i64 {
                    observed_end = observed_end && observed;
                }
                let contrast: f64 = minimum(255.0_f64, light - dark);
                if observed && (contrast >= to_f64(&(minimum_contrast[crate::numeric::checked_scratch_index(i)]))) && ((!found) || (contrast > best_contrast)) {
                    choice = candidate;
                    found = true;
                    best_contrast = contrast;
                    if contrast >= 255.0_f64 {
                        break;
                    }
                }
            }
            if found {
                { let __barry_value = choice; let __barry_index = crate::numeric::checked_scratch_index(i); positions[__barry_index] = __barry_value; };
                last_tick = step * row;
                any_live = true;
            }
            { let __barry_value = last_tick; let __barry_index = crate::numeric::checked_scratch_index(i); ends[__barry_index] = __barry_value; };
            if !observed_end {
                { let __barry_value = (-last_tick) - step; let __barry_index = crate::numeric::checked_scratch_index(i); ends[__barry_index] = __barry_value; };
            }
        }
        return any_live;
    }

    /// Stably order score indices with caller-provided merge scratch.
    /// NaN scores are rejected; false indicates the original deadline was reached.
    pub fn stable_order(&mut self, scores: &[f64], count: i64, indices: &mut [i64], work: &mut [i64], deadline: f64) -> bool { self.require_open(); self.__barry_execution.as_mut().expect("decoding execution is unbound").stable_order(scores, count, indices, work, deadline) }

    /// Admit a 50-leaf pattern wave from five evidence records and snapshot requested formats.
    /// Evidence stays borrowed until end_patterns; no overlapping numerical or matrix wave is allowed.
    pub fn begin_patterns(&mut self, records: &RecordPool, inputs: RunInputSlots, deadline: f64) {
        self.require_open();
        assert!(!self.active, "invalid pattern wave lifetime");
        self.__barry_execution.as_mut().expect("decoding execution is unbound")
            .begin_patterns(records, &mut self.wave, inputs, self.retail_subtypes, self.itf_options, deadline);
        self.active = true;
    }

    /// Drive/wait for one of five pattern families and publish completed leaves.
    /// False means the family is incomplete; completed leaves survive deadline expiry.
    pub fn await_patterns(&mut self, records: &RecordPool, family: i64) -> bool { assert!(!self.closed, "decoding numerical backend is closed"); assert!(self.active, "inactive pattern wave"); self.__barry_execution.as_mut().expect("decoding execution is unbound").await_patterns(records, &mut self.pattern_lane, &mut self.wave, family) }

    /// Retire the pattern wave and release its evidence borrow.
    /// With cancel_pending, queued leaves are cancelled rather than decoded; completed
    /// results remain publishable. Repeated retirement is harmless when inactive.
    pub fn end_patterns(&mut self, records: &RecordPool, cancel_pending: bool) { if !self.active { return; } self.__barry_execution.as_mut().expect("decoding execution is unbound").end_patterns(records, &mut self.pattern_lane, &mut self.wave, cancel_pending); self.active = false; }

    /// Admit up to 128 matrix jobs using the frame dimensions and original deadline.
    /// Snapshots region/known-source metadata; pixels remain borrowed until wave retirement.
    pub(crate) fn begin_matrix(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64) { self.require_open(); self.__barry_execution.as_mut().expect("decoding execution is unbound").begin_matrix(records, &mut self.matrix_wave, pixels, width, height, stride, deadline); self.matrix_active = true; }

    /// Drive/wait for a matrix job and publish only its completed result.
    /// The index must address the active wave. Expiry cancels unclaimed work without
    /// turning a partially written frontend into an accepted result.
    pub fn await_matrix(&mut self, records: &RecordPool, image: MatrixImage<'_>, index: i64) -> bool {
        assert!(!self.closed, "decoding numerical backend is closed");
        assert!(self.matrix_active, "inactive matrix wave");
        let outcome = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            self.__barry_execution.as_mut().expect("decoding execution is unbound")
                .await_matrix(records, &mut self.matrix_lane, &mut self.datamatrix_lane, &mut self.matrix_wave, image, index)
        }));
        match outcome {
            Ok(result) => result,
            Err(failure) => {
                if self.__barry_execution.as_mut().expect("decoding execution is unbound").matrix_failed() {
                    let _ = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| self.end_matrix(records, None, true)));
                }
                std::panic::resume_unwind(failure)
            }
        }
    }

    /// Retire all matrix readers before releasing borrowed pixels.
    /// Finishing pending portable jobs requires an image; cancellation needs no image
    /// and does not execute queued recognition. Completed result slots remain in their pools.
    pub fn end_matrix(&mut self, records: &RecordPool, image: Option<MatrixImage<'_>>, cancel_pending: bool) {
        if !self.matrix_active { return; }
        let outcome = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            self.__barry_execution.as_mut().expect("decoding execution is unbound")
                .end_matrix(records, &mut self.matrix_lane, &mut self.datamatrix_lane, &mut self.matrix_wave, image, cancel_pending)
        }));
        self.matrix_active = false;
        if let Err(failure) = outcome { std::panic::resume_unwind(failure); }
    }

    /// Retire pending execution and mark this object closed; subsequent recognition is invalid.
    /// Retained outputs are separate from borrowed input lifetimes.
    pub fn close(&mut self, records: &RecordPool) { if !self.closed { self.end_patterns(records, true); self.end_matrix(records, None, true); if let Some(execution) = self.__barry_execution.as_mut() { execution.close(); } self.matrix_lane.close(); self.datamatrix_lane.close(); self.closed = true; } }

    /// Read a parity-table bit for the requested row and digit position.
    pub fn parity_bit(&self, row: i64, digit: i64) -> i64 {
        if self.closed {
            panic!("{}", "decoding numerical backend is closed".to_string());
        }
        if (row < 0_i64) || (row >= 10_i64) || (digit < 0_i64) || (digit >= 6_i64) {
            panic!("{}", "invalid parity lookup".to_string());
        }
        return to_i64(&(asset_get_GRAY_PARITY((row * 6_i64) + digit)));
    }

    /// Return an embedded width hypothesis by element index; invalid indices panic.
    pub fn width_factor(&self, index: i64) -> f64 {
        if self.closed {
            panic!("{}", "decoding numerical backend is closed".to_string());
        }
        if (index < 0_i64) || (index >= 36_i64) {
            panic!("{}", "invalid width factor lookup".to_string());
        }
        return to_f64(&(asset_get_GRAY_WIDTH_FACTORS(index)));
    }

    /// Return an embedded position hypothesis by element index; invalid indices panic.
    pub fn position_fraction(&self, index: i64) -> f64 {
        if self.closed {
            panic!("{}", "decoding numerical backend is closed".to_string());
        }
        if (index < 0_i64) || (index >= 1024_i64) {
            panic!("{}", "invalid position lookup".to_string());
        }
        return to_f64(&(asset_get_GRAY_POSITIONS(index)));
    }
}

#[cfg(test)]
fn iata_profile(digits: usize) -> Vec<f64> {
    // Zint 2.15.0 backend/2of5.c: digit 0 uses 11331 in the bars,
    // each interleaved with a one-module gap; start 1111, stop 311.
    // All zeroes also make the 81st printed digit a valid zero check digit.
    [10, 1, 1, 1, 1].into_iter()
        .chain((0..digits).flat_map(|_| [1, 1, 1, 1, 3, 1, 3, 1, 1, 1]))
        .chain([3, 1, 1, 10])
        .enumerate()
        .flat_map(|(i, width)| std::iter::repeat_n(if i % 2 == 0 { 255. } else { 0. }, width))
        .collect()
}

#[cfg(all(test, not(target_arch = "wasm32")))]
mod requested_policy_tests {
    use super::*;
    use crate::options::{Symbology, SymbologySet};

    /// Regression contract: disabled pattern has no reading or expiry and enabled expiry does not publish.
    #[test]
    fn disabled_pattern_has_no_reading_or_expiry_and_enabled_expiry_does_not_publish() {
        let mut lane = DecodePatternLane::new();
        let mut output = DecodeRunResult::new();
        output.accepted = true;
        output.text.push_str("old");
        // Deliberately invalid run count: disabled policy must not inspect runs.
        lane.execute(&[], i64::MAX, false, FAMILY_CODE128,
            SymbologySet::EMPTY.with(Symbology::EanUpc), EanUpcSubtypeSet::ALL, ItfOptions::default(), 0., &mut output);
        assert!(output.complete && !output.accepted && output.text.is_empty());
        lane.execute(&[], i64::MAX, false, FAMILY_CODE128,
            SymbologySet::EMPTY.with(Symbology::Code128), EanUpcSubtypeSet::ALL, ItfOptions::default(), 0., &mut output);
        assert!(!output.complete && !output.accepted && output.text.is_empty());
        // Independent Code128 "A", including start, checksum and full stop.
        let runs = [10., 2., 1., 1., 2., 1., 4., 1., 1., 1., 3., 2., 3.,
            1., 3., 1., 1., 2., 3., 2., 3., 3., 1., 1., 1., 2., 10.];
        lane.execute(&runs, runs.len() as i64, false, FAMILY_CODE128,
            SymbologySet::EMPTY.with(Symbology::Code128), EanUpcSubtypeSet::ALL, ItfOptions::default(), f64::INFINITY, &mut output);
        assert!(output.complete && output.accepted);
        assert_eq!((output.text.as_str(), output.symbology.as_str()), ("A", "CODE_128"));
    }

    #[test]
    fn run_capacity_changes_only_for_enabled_iata_and_keeps_overflow_distinct() {
        use crate::options::ItfSubtypeSet;
        let requested = SymbologySet::EMPTY.with(Symbology::Itf).with(Symbology::Code128);
        let iata = ItfOptions::new(ItfSubtypeSet::EMPTY.with(ItfSubtype::Iata2Of5), Some(0), Some(0)).unwrap();
        let standard = ItfOptions::new(ItfSubtypeSet::EMPTY.with(ItfSubtype::Standard), None, None).unwrap();
        assert_eq!(pattern_run_limit(FAMILY_ITF, requested, iata), 819);
        assert_eq!(pattern_run_limit(FAMILY_ITF, requested, standard), 801);
        assert_eq!(pattern_run_limit(FAMILY_ITF, SymbologySet::EMPTY, iata), 801);
        assert_eq!(pattern_run_limit(FAMILY_CODE128, requested, iata), 801);

        let mut lane = DecodeNumericalLane::new();
        let DecodeRunInput { mut threshold, mut runs, mut reverse_runs, mut edges, .. } = DecodeRunInput::new();
        assert_eq!((runs.len(), reverse_runs.len(), edges.len()), (819, 819, 820));
        let profile: [f64; 821] = std::array::from_fn(|i| if i % 2 == 0 { 255. } else { 0. });
        for limit in [801, 819] {
            for n in [limit, limit + 1, limit + 2] {
                assert!(lane.run_mode_span(&profile, 0, n, 2, &[0.; 821], &[255.; 821],
                    &[0.; 821], 0., 255., 15, &mut threshold, &mut runs, &mut reverse_runs,
                    &mut edges, limit, f64::INFINITY));
                assert_eq!(lane.encoded_count, n.min(limit + 1));
                if n == limit {
                    assert_eq!(edges[n as usize], (n - 1) as f64);
                    assert!(runs[..n as usize].iter().rev().eq(&reverse_runs[..n as usize]));
                }
            }
        }
    }

    /// Regression contract: failed enabled matrix does not touch disabled alternate and reuses result.
    #[test]
    fn failed_enabled_matrix_does_not_touch_disabled_alternate_and_reuses_result() {
        let mut records = RecordPool::new();
        let regions = barry_core__cnn_region_slots(&mut records, 1);
        {
            let mut region = regions.get(&records, 0).borrow_mut();
            region.corners.copy_from_slice(&[16., 16., 64., 16., 64., 64., 16., 64.]);
        }
        let mut qr = QRFrontend::new(&mut records);
        let mut dm = DataMatrixFrontend::new(&mut records);
        let mut result = MatrixJobResult::new();
        let pixels = [255_u8; 80 * 80];
        let region = regions.get(&records, 0).borrow();
        dm.fit_error = 123.;
        dm.stop_code = 77;
        result.execute(&records, &mut qr, &mut dm, &region, BarryGray::new(&pixels),
            80, 80, 80, 1, f64::INFINITY, f64::INFINITY,
            SymbologySet::EMPTY.with(Symbology::QrCode));
        assert!(!result.accepted);
        assert_eq!((dm.fit_error, dm.stop_code), (123., 77));
        qr.fit_error = 321.;
        qr.stop_code = 88;
        result.execute(&records, &mut qr, &mut dm, &region, BarryGray::new(&pixels),
            80, 80, 80, 0, f64::INFINITY, f64::INFINITY,
            SymbologySet::EMPTY.with(Symbology::DataMatrix));
        assert!(!result.accepted);
        assert_eq!((qr.fit_error, qr.stop_code), (321., 88));
        result.execute(&records, &mut qr, &mut dm, &region, BarryGray::new(&[]),
            0, 0, 0, 0, 0., 0., SymbologySet::EMPTY);
        assert!(result.complete && !result.accepted);
        assert_eq!(result.stop_code, 0);
        assert_eq!((qr.fit_error, qr.stop_code), (321., 88));
        result.execute(&records, &mut qr, &mut dm, &region, BarryGray::new(&pixels),
            80, 80, 80, 0, 0., 0., SymbologySet::EMPTY.with(Symbology::QrCode));
        assert!(!result.complete && !result.accepted);
        assert_eq!(result.stop_code, 1);
    }

    #[test]
    fn known_matrix_sources_require_exact_qr_layout() {
        let mut records = RecordPool::new();
        let mut wave = MatrixJobWave::new(&mut records);
        wave.known_count = 1;
        for (version, size, subtype) in [(1, 21, crate::QrSubtype::Model1),
            (40, 177, crate::QrSubtype::Model2), (4, 17, crate::QrSubtype::MicroQr)] {
            wave.known_identities[0] = QrSourceIdentity { version, size, subtype: subtype as i64 };
            wave.validate_known_sources();
        }
        // Independently plausible values that cannot describe the same body.
        wave.known_identities[0].size = 33;
        assert!(std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            wave.validate_known_sources();
        })).is_err());
        wave.known_count = 0;
        wave.validate_known_sources();
        wave.known_count = 129;
        assert!(std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            wave.validate_known_sources();
        })).is_err());
    }
}
