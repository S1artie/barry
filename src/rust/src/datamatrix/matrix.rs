// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! ECC200 matrix consumer: physical validation, placement, RS blocks and mode parsing.
//! Input is row-major modules: 1 foreground, 0 background, -1 unknown/erasure.
//! Each data region loses its finder border before Utah/corner extraction. Unknown
//! bits mark whole codewords as erasures. Correction is accepted only after residual
//! syndromes vanish; syntax and charset checks are independent of geometric scoring.
//! Payload bytes and UTF-8 text are separate scanner-retained prefixes, overwritten by
//! reuse or close; callers needing immutable results must copy them. All stages share
//! one absolute perf_counter deadline and fixed constructor-allocated workspace.
// One-time import of authenticated adapted Rust; recognition arithmetic preserved.
use crate::algorithm::*;

/// Multiply byte-valued field elements in ECC200 GF(256); zero is handled before logarithm lookup.
pub fn barry_core__dm_mul(a: i64, b: i64) -> i64 {
    if (a == 0_i64) || (b == 0_i64) {
        return 0_i64;
    }
    return dm_gf_exp({ let __barry_left: i64 = dm_gf_log(a) + dm_gf_log(b); let __barry_right: i64 = 255_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } });
}

/// Divide field elements using logarithms; zero numerator returns zero and callers must supply a nonzero divisor.
pub fn barry_core__dm_div(a: i64, b: i64) -> i64 {
    if a == 0_i64 {
        return 0_i64;
    }
    return dm_gf_exp({ let __barry_left: i64 = (dm_gf_log(a) - dm_gf_log(b)) + 255_i64; let __barry_right: i64 = 255_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } });
}

/// Fixed-workspace ECC200 decoder with byte/text output and optional symbol metadata. Output prefixes are scanner-retained and invalidated on reset, another decode, or close.
#[derive(Debug)]
pub struct DmMatrixDecoder {
    /// Raw decoded byte workspace; only payload_length entries are valid, each 0..255. Copy before reuse/close.
    pub payload: crate::buffers::I64Buffer,
    /// UTF-8 byte workspace, separate from raw payload; valid only through utf8_length when has_text.
    pub utf8: crate::buffers::I64Buffer,
    /// Border-stripped row-major module cells, including -1 unknowns. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub _cells: crate::buffers::I64Buffer,
    /// Placement visitation flags preventing duplicate cell ownership. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub _visited: crate::buffers::I64Buffer,
    /// Extracted codeword bytes in placement order. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub _words: crate::buffers::I64Buffer,
    /// Per-codeword erasure flags. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub _unknown: crate::buffers::I64Buffer,
    /// Corrected data codewords in original interleaved order. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub _data: crate::buffers::I64Buffer,
    /// Current gathered RS data/parity block. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub _block: crate::buffers::I64Buffer,
    /// Known-erasure positions within the current RS block. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub _erasures: crate::buffers::I64Buffer,
    /// Consecutive-root syndrome values. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub _syndrome: crate::buffers::I64Buffer,
    /// Erasure-adjusted syndrome workspace. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub _modified: crate::buffers::I64Buffer,
    /// Current error-locator polynomial coefficients. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub _locator: crate::buffers::I64Buffer,
    /// Known-erasure locator polynomial coefficients. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub _erase_locator: crate::buffers::I64Buffer,
    /// Previous locator polynomial for recurrence. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub _previous: crate::buffers::I64Buffer,
    /// Saved locator coefficients during recurrence. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub _saved: crate::buffers::I64Buffer,
    /// Located erroneous codeword positions. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub _roots: crate::buffers::I64Buffer,
    /// Finite-field augmented magnitude equations. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub _equations: crate::buffers::I64Buffer,
    /// Valid raw payload byte count; zero after reset/failure.
    pub payload_length: i64,
    /// Valid UTF-8 byte count; zero after reset/failure.
    pub utf8_length: i64,
    /// Whether the complete payload has an available text representation; false is not an empty-string claim.
    pub has_text: bool,
    /// Reported ECI assignment; -1 means absent.
    pub eci: i64,
    /// Whether leading FNC1 declares GS1 content.
    pub gs1: bool,
    /// FNC1 position metadata; zero after reset.
    pub fnc1_position: i64,
    /// Application indicator; -1 means absent.
    pub application_indicator: i64,
    /// Macro metadata; zero means absent.
    pub py_macro: i64,
    /// Structured-append index; -1 means absent.
    pub sequence_index: i64,
    /// Structured-append symbol count; zero means absent.
    pub sequence_count: i64,
    /// Structured-append file identifier; -1 means absent.
    pub sequence_file_id: i64,
    /// Whether the reader-programming header was present.
    pub reader_programming: bool,
    /// Current symbol height in modules; zero when no result is exposed.
    pub rows: i64,
    /// Current symbol width in modules; zero when no result is exposed.
    pub columns: i64,
    /// Number of changed codewords accumulated across corrected RS blocks.
    pub corrected_codewords: i64,
    /// Whether processing has not stopped prematurely; does not by itself indicate decode success.
    pub complete: bool,
    /// Stop reason: zero normally, one for deadline exhaustion; frontend also uses two for its fitted-candidate cap.
    pub stop_code: i64,
    /// Decoder diagnostic: 0 none, 1 input, 2 placement/border, 4 RS, 5 syntax, 7 charset/scalar, 8 capacity, 9 deadline.
    pub error_code: i64,
    /// Original absolute perf_counter deadline shared by all decoder phases.
    pub _deadline: f64,
    /// Interior placement-grid row count after removing region borders.
    pub _nr: i64,
    /// Interior placement-grid column count after removing region borders.
    pub _nc: i64,
    /// Number of codewords extracted into placement scratch.
    pub _word_count: i64,
    /// Expected total codeword count including interleaved parity.
    pub _total: i64,
    /// Corrected data-codeword prefix length.
    pub _data_count: i64,
    /// Next corrected-data codeword index during high-level parsing.
    pub _position: i64,
    /// Raw payload offset at the start of the pending ECI text segment.
    pub _text_start: i64,
    /// Active segment ECI; -1 denotes the default/unspecified assignment.
    pub _active_eci: i64,
    /// Whether all text segments remain representable.
    pub _text_available: bool,
    /// Changed-codeword count for the most recently corrected block.
    pub _block_corrections: i64,
    /// Permanent closed state; subsequent processing is invalid.
    pub closed: bool,
}

impl DmMatrixDecoder {
    /// Construct the reusable workspace and initialize empty output/progress state; allocation occurs here rather than per hypothesis.
    pub fn new() -> Self {
        let mut __field_payload: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_utf8: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field__cells: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field__visited: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field__words: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field__unknown: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field__data: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field__block: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field__erasures: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field__syndrome: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field__modified: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field__locator: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field__erase_locator: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field__previous: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field__saved: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field__roots: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field__equations: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_payload_length = 0;
        let mut __field_utf8_length = 0;
        let mut __field_has_text = false;
        let mut __field_eci = 0;
        let mut __field_gs1 = false;
        let mut __field_fnc1_position = 0;
        let mut __field_application_indicator = 0;
        let mut __field_py_macro = 0;
        let mut __field_sequence_index = 0;
        let mut __field_sequence_count = 0;
        let mut __field_sequence_file_id = 0;
        let mut __field_reader_programming = false;
        let mut __field_rows = 0;
        let mut __field_columns = 0;
        let mut __field_corrected_codewords = 0;
        let mut __field_complete = false;
        let mut __field_stop_code = 0;
        let mut __field_error_code = 0;
        let mut __field__deadline = 0.0;
        let mut __field__nr = 0;
        let mut __field__nc = 0;
        let mut __field__word_count = 0;
        let mut __field__total = 0;
        let mut __field__data_count = 0;
        let mut __field__position = 0;
        let mut __field__text_start = 0;
        let mut __field__active_eci = 0;
        let mut __field__text_available = false;
        let mut __field__block_corrections = 0;
        let mut __field_closed = false;
        '__ctor_16: {
            __field_payload = crate::buffers::filled_i64(0_i64, usize::try_from(4096_i64).expect("negative capacity"));
            __field_utf8 = crate::buffers::filled_i64(0_i64, usize::try_from(8192_i64).expect("negative capacity"));
            __field__cells = crate::buffers::filled_i64(0_i64, usize::try_from(17424_i64).expect("negative capacity"));
            __field__visited = crate::buffers::filled_i64(0_i64, usize::try_from(17424_i64).expect("negative capacity"));
            __field__words = crate::buffers::filled_i64(0_i64, usize::try_from(2178_i64).expect("negative capacity"));
            __field__unknown = crate::buffers::filled_i64(0_i64, usize::try_from(2178_i64).expect("negative capacity"));
            __field__data = crate::buffers::filled_i64(0_i64, usize::try_from(1558_i64).expect("negative capacity"));
            __field__block = crate::buffers::filled_i64(0_i64, usize::try_from(255_i64).expect("negative capacity"));
            __field__erasures = crate::buffers::filled_i64(0_i64, usize::try_from(68_i64).expect("negative capacity"));
            __field__syndrome = crate::buffers::filled_i64(0_i64, usize::try_from(68_i64).expect("negative capacity"));
            __field__modified = crate::buffers::filled_i64(0_i64, usize::try_from(68_i64).expect("negative capacity"));
            __field__locator = crate::buffers::filled_i64(0_i64, usize::try_from(69_i64).expect("negative capacity"));
            __field__erase_locator = crate::buffers::filled_i64(0_i64, usize::try_from(69_i64).expect("negative capacity"));
            __field__previous = crate::buffers::filled_i64(0_i64, usize::try_from(69_i64).expect("negative capacity"));
            __field__saved = crate::buffers::filled_i64(0_i64, usize::try_from(69_i64).expect("negative capacity"));
            __field__roots = crate::buffers::filled_i64(0_i64, usize::try_from(68_i64).expect("negative capacity"));
            __field__equations = crate::buffers::filled_i64(0_i64, usize::try_from(4692_i64).expect("negative capacity"));
            __field_payload_length = 0_i64;
            __field_utf8_length = 0_i64;
            __field_has_text = false;
            __field_eci = -1_i64;
            __field_gs1 = false;
            __field_fnc1_position = 0_i64;
            __field_application_indicator = -1_i64;
            __field_py_macro = 0_i64;
            __field_sequence_index = -1_i64;
            __field_sequence_count = 0_i64;
            __field_sequence_file_id = -1_i64;
            __field_reader_programming = false;
            __field_rows = 0_i64;
            __field_columns = 0_i64;
            __field_corrected_codewords = 0_i64;
            __field_complete = true;
            __field_stop_code = 0_i64;
            __field_error_code = 0_i64;
            __field__deadline = 0.0_f64;
            __field__nr = 0_i64;
            __field__nc = 0_i64;
            __field__word_count = 0_i64;
            __field__total = 0_i64;
            __field__data_count = 0_i64;
            __field__position = 0_i64;
            __field__text_start = 0_i64;
            __field__active_eci = -1_i64;
            __field__text_available = true;
            __field__block_corrections = 0_i64;
            __field_closed = false;
        }
        DmMatrixDecoder {
            payload: __field_payload,
            utf8: __field_utf8,
            _cells: __field__cells,
            _visited: __field__visited,
            _words: __field__words,
            _unknown: __field__unknown,
            _data: __field__data,
            _block: __field__block,
            _erasures: __field__erasures,
            _syndrome: __field__syndrome,
            _modified: __field__modified,
            _locator: __field__locator,
            _erase_locator: __field__erase_locator,
            _previous: __field__previous,
            _saved: __field__saved,
            _roots: __field__roots,
            _equations: __field__equations,
            payload_length: __field_payload_length,
            utf8_length: __field_utf8_length,
            has_text: __field_has_text,
            eci: __field_eci,
            gs1: __field_gs1,
            fnc1_position: __field_fnc1_position,
            application_indicator: __field_application_indicator,
            py_macro: __field_py_macro,
            sequence_index: __field_sequence_index,
            sequence_count: __field_sequence_count,
            sequence_file_id: __field_sequence_file_id,
            reader_programming: __field_reader_programming,
            rows: __field_rows,
            columns: __field_columns,
            corrected_codewords: __field_corrected_codewords,
            complete: __field_complete,
            stop_code: __field_stop_code,
            error_code: __field_error_code,
            _deadline: __field__deadline,
            _nr: __field__nr,
            _nc: __field__nc,
            _word_count: __field__word_count,
            _total: __field__total,
            _data_count: __field__data_count,
            _position: __field__position,
            _text_start: __field__text_start,
            _active_eci: __field__active_eci,
            _text_available: __field__text_available,
            _block_corrections: __field__block_corrections,
            closed: __field_closed,
        }
    }

    /// Clear previously exposed byte/text prefixes and restore absent metadata sentinels; scratch capacity remains allocated.
    pub fn _reset_output(&mut self) {
        let _i: i64 = 0_i64;
        for i in 0_i64..self.payload_length {
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.payload[__barry_index] = __barry_value; };
        }
        for i in 0_i64..self.utf8_length {
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.utf8[__barry_index] = __barry_value; };
        }
        { let __barry_value = 0_i64; self.payload_length = __barry_value; };
        { let __barry_value = 0_i64; self.utf8_length = __barry_value; };
        { let __barry_value = false; self.has_text = __barry_value; };
        { let __barry_value = -1_i64; self.eci = __barry_value; };
        { let __barry_value = false; self.gs1 = __barry_value; };
        { let __barry_value = 0_i64; self.fnc1_position = __barry_value; };
        { let __barry_value = -1_i64; self.application_indicator = __barry_value; };
        self.py_macro = 0_i64;
        { let __barry_value = -1_i64; self.sequence_index = __barry_value; };
        { let __barry_value = 0_i64; self.sequence_count = __barry_value; };
        { let __barry_value = -1_i64; self.sequence_file_id = __barry_value; };
        { let __barry_value = false; self.reader_programming = __barry_value; };
        { let __barry_value = 0_i64; self.rows = __barry_value; };
        { let __barry_value = 0_i64; self.columns = __barry_value; };
        { let __barry_value = 0_i64; self.corrected_codewords = __barry_value; };
    }

    /// Permanently close this backend; frontend/decoder output is reset where applicable. Further processing is invalid.
    pub fn close(&mut self) {
        self._reset_output();
        { let __barry_value = true; self.closed = __barry_value; };
    }

    /// Check the active absolute deadline and record incomplete/stop state when exhausted.
    pub fn _expired(&mut self) -> bool {
        if perf_counter() >= self._deadline {
            { let __barry_value = false; self.complete = __barry_value; };
            { let __barry_value = 1_i64; self.stop_code = __barry_value; };
            { let __barry_value = 9_i64; self.error_code = __barry_value; };
            return true;
        }
        return false;
    }

    /// Validate module values and each physical region border independently, then copy only interior cells into placement scratch.
    pub fn _load(&mut self, matrix: &[i64], rows: i64, columns: i64, layout: i64) -> bool {
        let rr: i64 = dm_layout(layout, 3_i64);
        let rc: i64 = dm_layout(layout, 4_i64);
        { let __barry_value = rows - (2_i64 * ({ let __barry_left: i64 = rows; let __barry_right: i64 = rr; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } })); self._nr = __barry_value; };
        { let __barry_value = columns - (2_i64 * ({ let __barry_left: i64 = columns; let __barry_right: i64 = rc; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } })); self._nc = __barry_value; };
        let mut y: i64 = 0_i64;
        let mut x: i64 = 0_i64;
        let _by: i64 = 0_i64;
        let _bx: i64 = 0_i64;
        let _side: i64 = 0_i64;
        let _k: i64 = 0_i64;
        let mut value: i64;
        for y in 0_i64..rows {
            if self._expired() {
                return false;
            }
            for x in 0_i64..columns {
                value = to_i64(&(matrix[crate::numeric::checked_scratch_index((y * columns) + x)]));
                if (value < (-1_i64)) || (value > 1_i64) {
                    { let __barry_value = 1_i64; self.error_code = __barry_value; };
                    return false;
                }
                let ry: i64 = { let __barry_left: i64 = y; let __barry_right: i64 = rr; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
                let rx: i64 = { let __barry_left: i64 = x; let __barry_right: i64 = rc; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
                if (ry != 0_i64) && (ry != (rr - 1_i64)) && (rx != 0_i64) && (rx != (rc - 1_i64)) {
                    let offset: i64 = (((((y - (2_i64 * ({ let __barry_left: i64 = y; let __barry_right: i64 = rr; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }))) - 1_i64) * self._nc) + x) - (2_i64 * ({ let __barry_left: i64 = x; let __barry_right: i64 = rc; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }))) - 1_i64;
                    { let __barry_value = value; let __barry_index = crate::numeric::checked_scratch_index(offset); self._cells[__barry_index] = __barry_value; };
                    { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(offset); self._visited[__barry_index] = __barry_value; };
                }
            }
        }
        let mut by: i64 = 0_i64;
        while by < rows {
            let mut bx: i64 = 0_i64;
            while bx < columns {
                for side in 0_i64..4_i64 {
                    let count: i64 = if side < 2_i64 { rc } else { rr };
                    let mut known: i64 = 0_i64;
                    let mut errors: i64 = 0_i64;
                    for k in 0_i64..count {
                        y = by;
                        x = bx + k;
                        let mut expected: i64 = 1_i64 - ({ let __barry_left: i64 = k; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } });
                        if side == 1_i64 {
                            y = (by + rr) - 1_i64;
                            expected = 1_i64;
                        } else if side == 2_i64 {
                            x = bx;
                            y = by + k;
                            expected = 1_i64;
                        } else if side == 3_i64 {
                            x = (bx + rc) - 1_i64;
                            y = by + k;
                            expected = { let __barry_left: i64 = k; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
                        }
                        value = to_i64(&(matrix[crate::numeric::checked_scratch_index((y * columns) + x)]));
                        if value >= 0_i64 {
                            known += 1_i64;
                            if value != expected {
                                errors += 1_i64;
                            }
                        }
                    }
                    if ((known * 4_i64) < (count * 3_i64)) || ((errors * 4_i64) > known) {
                        { let __barry_value = 2_i64; self.error_code = __barry_value; };
                        return false;
                    }
                }
                bx += (rc) as i64;
            }
            by += (rr) as i64;
        }
        return true;
    }

    /// Read and mark one placement cell with ECC200 negative-coordinate wrapping; return -2 for invalid/repeated placement.
    pub fn _module(&mut self, mut row: i64, mut column: i64) -> i64 {
        if row < 0_i64 {
            row += self._nr;
            column += 4_i64 - ({ let __barry_left: i64 = self._nr + 4_i64; let __barry_right: i64 = 8_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } });
        }
        if column < 0_i64 {
            column += self._nc;
            row += 4_i64 - ({ let __barry_left: i64 = self._nc + 4_i64; let __barry_right: i64 = 8_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } });
        }
        if (row < 0_i64) || (row >= self._nr) || (column < 0_i64) || (column >= self._nc) {
            { let __barry_value = 2_i64; self.error_code = __barry_value; };
            return -2_i64;
        }
        let index: i64 = (row * self._nc) + column;
        if to_i64(&(self._visited[crate::numeric::checked_scratch_index(index)])) != 0_i64 {
            { let __barry_value = 2_i64; self.error_code = __barry_value; };
            return -2_i64;
        }
        { let __barry_value = 1_i64; let __barry_index = crate::numeric::checked_scratch_index(index); self._visited[__barry_index] = __barry_value; };
        return to_i64(&(to_i64(&(self._cells[crate::numeric::checked_scratch_index(index)]))));
    }

    /// Extract one Utah or special-corner codeword, propagating unknown modules to its erasure marker.
    pub fn _word(&mut self, row: i64, column: i64, kind: i64) -> bool {
        if self._word_count >= self._total {
            { let __barry_value = 2_i64; self.error_code = __barry_value; };
            return false;
        }
        let mut word: i64 = 0_i64;
        let mut unknown: i64 = 0_i64;
        for bit in 0_i64..8_i64 {
            let mut y: i64 = row;
            let mut x: i64 = column;
            if kind == 0_i64 {
                if bit < 2_i64 {
                    y -= 2_i64;
                    x += bit - 2_i64;
                } else if bit < 5_i64 {
                    y -= 1_i64;
                    x += bit - 4_i64;
                } else {
                    x += bit - 7_i64;
                }
            } else if kind == 1_i64 {
                if bit < 3_i64 {
                    y = self._nr - 1_i64;
                    x = bit;
                } else if bit < 5_i64 {
                    y = 0_i64;
                    x = (self._nc + bit) - 5_i64;
                } else {
                    y = bit - 4_i64;
                    x = self._nc - 1_i64;
                }
            } else if (kind == 2_i64) || (kind == 3_i64) {
                if bit < 3_i64 {
                    y = (self._nr - 3_i64) + bit;
                    x = 0_i64;
                } else if kind == 2_i64 {
                    y = if bit < 7_i64 { 0_i64 } else { 1_i64 };
                    x = if bit < 7_i64 { (self._nc + bit) - 7_i64 } else { self._nc - 1_i64 };
                } else if bit < 5_i64 {
                    y = 0_i64;
                    x = (self._nc + bit) - 5_i64;
                } else {
                    y = bit - 4_i64;
                    x = self._nc - 1_i64;
                }
            } else if bit < 2_i64 {
                y = self._nr - 1_i64;
                x = if bit == 0_i64 { 0_i64 } else { self._nc - 1_i64 };
            } else {
                y = if bit < 5_i64 { 0_i64 } else { 1_i64 };
                x = (self._nc - 3_i64) + ({ let __barry_left: i64 = bit - 2_i64; let __barry_right: i64 = 3_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } });
            }
            let mut value: i64 = self._module(y, x);
            if value == (-2_i64) {
                return false;
            }
            if value < 0_i64 {
                unknown = 1_i64;
                value = 0_i64;
            }
            word = (word << 1_i64) | value;
        }
        { let __barry_value = word; let __barry_index = crate::numeric::checked_scratch_index(self._word_count); self._words[__barry_index] = __barry_value; };
        { let __barry_value = unknown; let __barry_index = crate::numeric::checked_scratch_index(self._word_count); self._unknown[__barry_index] = __barry_value; };
        self._word_count += 1_i64;
        return true;
    }

    /// Traverse ECC200 diagonal placement and special corners into codewords while checking placement consistency.
    pub fn _extract(&mut self) -> bool {
        { let __barry_value = 0_i64; self._word_count = __barry_value; };
        let mut row: i64 = 4_i64;
        let mut column: i64 = 0_i64;
        loop {
            if self._expired() {
                return false;
            }
            if (row == self._nr) && (column == 0_i64) && (!self._word(0_i64, 0_i64, 1_i64)) {
                return false;
            }
            if (row == (self._nr - 2_i64)) && (column == 0_i64) && (({ let __barry_left: i64 = self._nc; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) != 0_i64) && (!self._word(0_i64, 0_i64, 2_i64)) {
                return false;
            }
            if (row == (self._nr - 2_i64)) && (column == 0_i64) && (({ let __barry_left: i64 = self._nc; let __barry_right: i64 = 8_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 4_i64) && (!self._word(0_i64, 0_i64, 3_i64)) {
                return false;
            }
            if (row == (self._nr + 4_i64)) && (column == 2_i64) && (({ let __barry_left: i64 = self._nc; let __barry_right: i64 = 8_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (!self._word(0_i64, 0_i64, 4_i64)) {
                return false;
            }
            loop {
                if (row < self._nr) && (column >= 0_i64) && (to_i64(&(self._visited[crate::numeric::checked_scratch_index((row * self._nc) + column)])) == 0_i64) {
                    if !self._word(row, column, 0_i64) {
                        return false;
                    }
                }
                row -= 2_i64;
                column += 2_i64;
                if (row < 0_i64) || (column >= self._nc) {
                    break;
                }
            }
            row += 1_i64;
            column += 3_i64;
            loop {
                if (row >= 0_i64) && (column < self._nc) && (to_i64(&(self._visited[crate::numeric::checked_scratch_index((row * self._nc) + column)])) == 0_i64) {
                    if !self._word(row, column, 0_i64) {
                        return false;
                    }
                }
                row += 2_i64;
                column -= 2_i64;
                if (row >= self._nr) || (column < 0_i64) {
                    break;
                }
            }
            row += 3_i64;
            column += 1_i64;
            if (row >= self._nr) && (column >= self._nc) {
                break;
            }
        }
        if self._word_count != self._total {
            { let __barry_value = 2_i64; self.error_code = __barry_value; };
            return false;
        }
        let _y: i64 = 0_i64;
        let _x: i64 = 0_i64;
        for y in 0_i64..self._nr {
            if self._expired() {
                return false;
            }
            for x in 0_i64..self._nc {
                let index: i64 = (y * self._nc) + x;
                if to_i64(&(self._visited[crate::numeric::checked_scratch_index(index)])) == 0_i64 {
                    if (y < (self._nr - 2_i64)) || (x < (self._nc - 2_i64)) {
                        { let __barry_value = 2_i64; self.error_code = __barry_value; };
                        return false;
                    }
                    // Unowned filler carries no codeword bits; its observed polarity
                    // cannot invalidate the extracted, independently protected stream.
                }
            }
        }
        return true;
    }

    /// Evaluate the current RS block at consecutive field roots; true means nonzero syndromes or interrupted evaluation.
    pub fn _syndromes(&mut self, length: i64, ec: i64) -> bool {
        let mut nonzero: bool = false;
        let _k: i64 = 0_i64;
        let _j: i64 = 0_i64;
        for k in 0_i64..ec {
            if self._expired() {
                return true;
            }
            let x: i64 = dm_gf_exp(k + 1_i64);
            let mut value: i64 = 0_i64;
            for j in 0_i64..length {
                value = barry_core__dm_mul(value, x) ^ to_i64(&(to_i64(&(self._block[crate::numeric::checked_scratch_index(j)]))));
            }
            { let __barry_value = value; let __barry_index = crate::numeric::checked_scratch_index(k); self._syndrome[__barry_index] = __barry_value; };
            if value != 0_i64 {
                nonzero = true;
            }
        }
        return nonzero;
    }

    /// Correct one RS block with erasures and unknown errors using locator roots and a finite-field linear solve; reject excess damage and nonzero residual syndromes.
    pub fn _correct(&mut self, length: i64, ec: i64, erasures: i64) -> bool {
        { let __barry_value = 0_i64; self._block_corrections = __barry_value; };
        if erasures > ec {
            return false;
        }
        if !self._syndromes(length, ec) {
            return self.complete;
        }
        if !self.complete {
            return false;
        }
        let _i: i64 = 0_i64;
        let _j: i64 = 0_i64;
        let _k: i64 = 0_i64;
        let mut position: i64 = 0_i64;
        let _pivot: i64 = 0_i64;
        for i in 0_i64..69_i64 {
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self._erase_locator[__barry_index] = __barry_value; };
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self._locator[__barry_index] = __barry_value; };
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self._previous[__barry_index] = __barry_value; };
        }
        { let __barry_value = 1_i64; let __barry_index = crate::numeric::checked_scratch_index(0_i64); self._erase_locator[__barry_index] = __barry_value; };
        let mut degree: i64 = 0_i64;
        let mut x: i64;
        for i in 0_i64..erasures {
            x = dm_gf_exp({ let __barry_left: i64 = (length - 1_i64) - to_i64(&(to_i64(&(self._erasures[crate::numeric::checked_scratch_index(i)])))); let __barry_right: i64 = 255_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } });
            let mut j: i64 = degree + 1_i64;
            while j > 0_i64 {
                { let __barry_value = to_i64(&(to_i64(&(self._erase_locator[crate::numeric::checked_scratch_index(j)])))) ^ barry_core__dm_mul(x, to_i64(&(to_i64(&(self._erase_locator[crate::numeric::checked_scratch_index(j - 1_i64)]))))); let __barry_index = crate::numeric::checked_scratch_index(j); self._erase_locator[__barry_index] = __barry_value; };
                j -= 1 as i64;
            }
            degree += 1_i64;
        }
        let mut value: i64;
        for k in erasures..ec {
            value = 0_i64;
            for j in 0_i64..(erasures + 1_i64) {
                value ^= barry_core__dm_mul(to_i64(&(to_i64(&(self._erase_locator[crate::numeric::checked_scratch_index(j)])))), to_i64(&(to_i64(&(self._syndrome[crate::numeric::checked_scratch_index(k - j)])))));
            }
            { let __barry_value = value; let __barry_index = crate::numeric::checked_scratch_index(k - erasures); self._modified[__barry_index] = __barry_value; };
        }
        { let __barry_value = 1_i64; let __barry_index = crate::numeric::checked_scratch_index(0_i64); self._locator[__barry_index] = __barry_value; };
        { let __barry_value = 1_i64; let __barry_index = crate::numeric::checked_scratch_index(0_i64); self._previous[__barry_index] = __barry_value; };
        degree = 0_i64;
        let mut shift: i64 = 1_i64;
        let mut last: i64 = 1_i64;
        let mut factor: i64;
        for k in 0_i64..(ec - erasures) {
            if self._expired() {
                return false;
            }
            let mut discrepancy: i64 = to_i64(&(to_i64(&(self._modified[crate::numeric::checked_scratch_index(k)]))));
            for j in 1_i64..(degree + 1_i64) {
                discrepancy ^= barry_core__dm_mul(to_i64(&(to_i64(&(self._locator[crate::numeric::checked_scratch_index(j)])))), to_i64(&(to_i64(&(self._modified[crate::numeric::checked_scratch_index(k - j)])))));
            }
            if discrepancy == 0_i64 {
                shift += 1_i64;
            } else {
                for j in 0_i64..69_i64 {
                    { let __barry_value = to_i64(&(self._locator[crate::numeric::checked_scratch_index(j)])); let __barry_index = crate::numeric::checked_scratch_index(j); self._saved[__barry_index] = __barry_value; };
                }
                factor = barry_core__dm_div(discrepancy, last);
                for j in shift..(ec + 1_i64) {
                    { let __barry_value = to_i64(&(to_i64(&(self._locator[crate::numeric::checked_scratch_index(j)])))) ^ barry_core__dm_mul(factor, to_i64(&(to_i64(&(self._previous[crate::numeric::checked_scratch_index(j - shift)]))))); let __barry_index = crate::numeric::checked_scratch_index(j); self._locator[__barry_index] = __barry_value; };
                }
                if (2_i64 * degree) <= k {
                    degree = (k + 1_i64) - degree;
                    for j in 0_i64..69_i64 {
                        { let __barry_value = to_i64(&(self._saved[crate::numeric::checked_scratch_index(j)])); let __barry_index = crate::numeric::checked_scratch_index(j); self._previous[__barry_index] = __barry_value; };
                    }
                    last = discrepancy;
                    shift = 1_i64;
                } else {
                    shift += 1_i64;
                }
            }
        }
        if ((2_i64 * degree) + erasures) > ec {
            return false;
        }
        for j in 0_i64..69_i64 {
            { let __barry_value = to_i64(&(self._locator[crate::numeric::checked_scratch_index(j)])); let __barry_index = crate::numeric::checked_scratch_index(j); self._saved[__barry_index] = __barry_value; };
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(j); self._locator[__barry_index] = __barry_value; };
        }
        for i in 0_i64..(degree + 1_i64) {
            for j in 0_i64..(erasures + 1_i64) {
                { let __barry_value = to_i64(&(to_i64(&(self._locator[crate::numeric::checked_scratch_index(i + j)])))) ^ barry_core__dm_mul(to_i64(&(to_i64(&(self._saved[crate::numeric::checked_scratch_index(i)])))), to_i64(&(to_i64(&(self._erase_locator[crate::numeric::checked_scratch_index(j)]))))); let __barry_index = crate::numeric::checked_scratch_index(i + j); self._locator[__barry_index] = __barry_value; };
            }
        }
        degree += erasures;
        if degree == 0_i64 {
            return false;
        }
        let mut roots: i64 = 0_i64;
        for position in 0_i64..length {
            if (({ let __barry_left: i64 = position; let __barry_right: i64 = 16_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && self._expired() {
                return false;
            }
            x = dm_gf_exp({ let __barry_left: i64 = 255_i64 - ((length - 1_i64) - position); let __barry_right: i64 = 255_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } });
            value = to_i64(&(to_i64(&(self._locator[crate::numeric::checked_scratch_index(degree)]))));
            let mut j: i64 = degree - 1_i64;
            while j > (-1_i64) {
                value = barry_core__dm_mul(value, x) ^ to_i64(&(to_i64(&(self._locator[crate::numeric::checked_scratch_index(j)]))));
                j -= 1 as i64;
            }
            if value == 0_i64 {
                if roots >= degree {
                    return false;
                }
                { let __barry_value = position; let __barry_index = crate::numeric::checked_scratch_index(roots); self._roots[__barry_index] = __barry_value; };
                roots += 1_i64;
            }
        }
        if roots != degree {
            return false;
        }
        for i in 0_i64..degree {
            x = dm_gf_exp((length - 1_i64) - to_i64(&(to_i64(&(self._roots[crate::numeric::checked_scratch_index(i)])))));
            value = x;
            for j in 0_i64..degree {
                { let __barry_value = value; let __barry_index = crate::numeric::checked_scratch_index((j * 69_i64) + i); self._equations[__barry_index] = __barry_value; };
                value = barry_core__dm_mul(value, x);
            }
            { let __barry_value = to_i64(&(self._syndrome[crate::numeric::checked_scratch_index(i)])); let __barry_index = crate::numeric::checked_scratch_index((i * 69_i64) + degree); self._equations[__barry_index] = __barry_value; };
        }
        for pivot in 0_i64..degree {
            if self._expired() {
                return false;
            }
            let mut source: i64 = pivot;
            while (source < degree) && (to_i64(&(self._equations[crate::numeric::checked_scratch_index((source * 69_i64) + pivot)])) == 0_i64) {
                source += 1_i64;
            }
            if source == degree {
                return false;
            }
            if source != pivot {
                for j in pivot..(degree + 1_i64) {
                    let temporary: i64 = to_i64(&(to_i64(&(self._equations[crate::numeric::checked_scratch_index((pivot * 69_i64) + j)]))));
                    { let __barry_value = to_i64(&(self._equations[crate::numeric::checked_scratch_index((source * 69_i64) + j)])); let __barry_index = crate::numeric::checked_scratch_index((pivot * 69_i64) + j); self._equations[__barry_index] = __barry_value; };
                    { let __barry_value = temporary; let __barry_index = crate::numeric::checked_scratch_index((source * 69_i64) + j); self._equations[__barry_index] = __barry_value; };
                }
            }
            value = to_i64(&(to_i64(&(self._equations[crate::numeric::checked_scratch_index((pivot * 69_i64) + pivot)]))));
            for j in pivot..(degree + 1_i64) {
                { let __barry_value = barry_core__dm_div(to_i64(&(to_i64(&(self._equations[crate::numeric::checked_scratch_index((pivot * 69_i64) + j)])))), value); let __barry_index = crate::numeric::checked_scratch_index((pivot * 69_i64) + j); self._equations[__barry_index] = __barry_value; };
            }
            for i in 0_i64..degree {
                if i != pivot {
                    factor = to_i64(&(to_i64(&(self._equations[crate::numeric::checked_scratch_index((i * 69_i64) + pivot)]))));
                    if factor != 0_i64 {
                        for j in pivot..(degree + 1_i64) {
                            { let __barry_value = to_i64(&(to_i64(&(self._equations[crate::numeric::checked_scratch_index((i * 69_i64) + j)])))) ^ barry_core__dm_mul(factor, to_i64(&(to_i64(&(self._equations[crate::numeric::checked_scratch_index((pivot * 69_i64) + j)]))))); let __barry_index = crate::numeric::checked_scratch_index((i * 69_i64) + j); self._equations[__barry_index] = __barry_value; };
                        }
                    }
                }
            }
        }
        for i in 0_i64..degree {
            value = to_i64(&(to_i64(&(self._equations[crate::numeric::checked_scratch_index((i * 69_i64) + degree)]))));
            if value != 0_i64 {
                position = to_i64(&(to_i64(&(self._roots[crate::numeric::checked_scratch_index(i)]))));
                { let __barry_value = to_i64(&(to_i64(&(self._block[crate::numeric::checked_scratch_index(position)])))) ^ value; let __barry_index = crate::numeric::checked_scratch_index(position); self._block[__barry_index] = __barry_value; };
                self._block_corrections += 1_i64;
            }
        }
        return (!self._syndromes(length, ec)) && self.complete;
    }

    /// Gather, correct and scatter RS blocks, including unequal data block lengths in the largest symbol.
    pub fn _deinterleave(&mut self, layout: i64) -> bool {
        let capacity: i64 = dm_layout(layout, 2_i64);
        let maximum: i64 = dm_layout(layout, 5_i64);
        let ec: i64 = dm_layout(layout, 6_i64);
        let blocks: i64 = { let __barry_left: i64 = (capacity + maximum) - 1_i64; let __barry_right: i64 = maximum; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
        let mut corrections: i64 = 0_i64;
        let _block: i64 = 0_i64;
        let _j: i64 = 0_i64;
        for block in 0_i64..blocks {
            if self._expired() {
                return false;
            }
            let data: i64 = ({ let __barry_left: i64 = (capacity - 1_i64) - block; let __barry_right: i64 = blocks; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) + 1_i64;
            let mut erasures: i64 = 0_i64;
            for j in 0_i64..(data + ec) {
                let source: i64 = if j < data { (j * blocks) + block } else { (capacity + ((j - data) * blocks)) + block };
                { let __barry_value = to_i64(&(self._words[crate::numeric::checked_scratch_index(source)])); let __barry_index = crate::numeric::checked_scratch_index(j); self._block[__barry_index] = __barry_value; };
                if to_i64(&(self._unknown[crate::numeric::checked_scratch_index(source)])) != 0_i64 {
                    if erasures >= ec {
                        return false;
                    }
                    { let __barry_value = j; let __barry_index = crate::numeric::checked_scratch_index(erasures); self._erasures[__barry_index] = __barry_value; };
                    erasures += 1_i64;
                }
            }
            if !self._correct(data + ec, ec, erasures) {
                return false;
            }
            corrections += self._block_corrections;
            for j in 0_i64..data {
                { let __barry_value = to_i64(&(self._block[crate::numeric::checked_scratch_index(j)])); let __barry_index = crate::numeric::checked_scratch_index((j * blocks) + block); self._data[__barry_index] = __barry_value; };
            }
        }
        { let __barry_value = corrections; self.corrected_codewords = __barry_value; };
        { let __barry_value = capacity; self._data_count = __barry_value; };
        return true;
    }

    /// Append one raw byte (0..255) to the 4096-byte payload prefix; record capacity/value/deadline failure.
    pub fn _append(&mut self, value: i64) -> bool {
        if (value < 0_i64) || (value > 255_i64) {
            { let __barry_value = 5_i64; self.error_code = __barry_value; };
            return false;
        }
        if self.payload_length >= 4096_i64 {
            { let __barry_value = 8_i64; self.error_code = __barry_value; };
            return false;
        }
        if (({ let __barry_left: i64 = self.payload_length; let __barry_right: i64 = 64_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && self._expired() {
            return false;
        }
        { let __barry_value = value; let __barry_index = crate::numeric::checked_scratch_index(self.payload_length); self.payload[__barry_index] = __barry_value; };
        self.payload_length += 1_i64;
        return true;
    }

    /// Flush the current text segment and append the FNC1 group separator byte to payload and text.
    pub fn _separator(&mut self) -> bool {
        if (!self._flush_text()) || (!self._append(29_i64)) || (!self._emit(29_i64)) {
            return false;
        }
        { let __barry_value = self.payload_length; self._text_start = __barry_value; };
        return true;
    }

    /// Encode a Unicode scalar into the 8192-byte UTF-8 workspace, rejecting surrogates and overflow.
    pub fn _emit(&mut self, cp: i64) -> bool {
        if (cp < 0_i64) || (cp > 1114111_i64) || ((55296_i64 <= cp) && (cp <= 57343_i64)) {
            { let __barry_value = 7_i64; self.error_code = __barry_value; };
            return false;
        }
        let mut width: i64 = 1_i64;
        if cp >= 128_i64 {
            width = 2_i64;
        }
        if cp >= 2048_i64 {
            width = 3_i64;
        }
        if cp >= 65536_i64 {
            width = 4_i64;
        }
        if (self.utf8_length + width) > 8192_i64 {
            { let __barry_value = 8_i64; self.error_code = __barry_value; };
            return false;
        }
        let mut value: i64 = cp;
        let mut i: i64 = width - 1_i64;
        while i > 0_i64 {
            { let __barry_value = 128_i64 | (value & 63_i64); let __barry_index = crate::numeric::checked_scratch_index(self.utf8_length + i); self.utf8[__barry_index] = __barry_value; };
            value >>= 6_i64;
            i -= 1 as i64;
        }
        let mut prefix: i64 = 0_i64;
        if width == 2_i64 {
            prefix = 192_i64;
        } else if width == 3_i64 {
            prefix = 224_i64;
        } else if width == 4_i64 {
            prefix = 240_i64;
        }
        { let __barry_value = prefix | value; let __barry_index = crate::numeric::checked_scratch_index(self.utf8_length); self.utf8[__barry_index] = __barry_value; };
        self.utf8_length += width;
        return true;
    }

    /// Convert the pending payload segment under its active ECI; preserve byte payload independently of whether text is available.
    pub fn _flush_text(&mut self) -> bool {
        let eci: i64 = self._active_eci;
        let known: bool = ((((-1_i64) <= eci) && (eci <= 35_i64)) && (eci != 14_i64) && (eci != 19_i64)) || (eci == 170_i64);
        if !known {
            { let __barry_value = false; self._text_available = __barry_value; };
            { let __barry_value = self.payload_length; self._text_start = __barry_value; };
            return true;
        }
        let mut i: i64 = self._text_start;
        while i < self.payload_length {
            if (({ let __barry_left: i64 = i; let __barry_right: i64 = 64_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && self._expired() {
                return false;
            }
            let mut a: i64 = to_i64(&(to_i64(&(self.payload[crate::numeric::checked_scratch_index(i)]))));
            i += 1_i64;
            let mut cp: i64 = a;
            let mut b: i64;
            let c: i64;
            let d: i64;
            if eci == (-1_i64) {
                if a > 127_i64 {
                    { let __barry_value = false; self._text_available = __barry_value; };
                    continue;
                }
            } else if (eci == 27_i64) || (eci == 170_i64) {
                if (a > 127_i64) || ((eci == 170_i64) && ((a == 35_i64) || (a == 36_i64) || (a == 64_i64) || ((91_i64 <= a) && (a <= 94_i64)) || (a == 96_i64) || ((123_i64 <= a) && (a <= 126_i64)))) {
                    cp = -1_i64;
                }
            } else if eci == 26_i64 {
                let mut width: i64 = 1_i64;
                let mut minimum: i64 = 0_i64;
                if (194_i64 <= a) && (a <= 223_i64) {
                    width = 2_i64;
                    cp = a & 31_i64;
                    minimum = 128_i64;
                } else if (224_i64 <= a) && (a <= 239_i64) {
                    width = 3_i64;
                    cp = a & 15_i64;
                    minimum = 2048_i64;
                } else if (240_i64 <= a) && (a <= 244_i64) {
                    width = 4_i64;
                    cp = a & 7_i64;
                    minimum = 65536_i64;
                } else if a >= 128_i64 {
                    cp = -1_i64;
                }
                for _j in 1_i64..width {
                    if i >= self.payload_length {
                        cp = -1_i64;
                        break;
                    }
                    b = to_i64(&(to_i64(&(self.payload[crate::numeric::checked_scratch_index(i)]))));
                    i += 1_i64;
                    if (b < 128_i64) || (b > 191_i64) {
                        cp = -1_i64;
                        break;
                    }
                    cp = (cp << 6_i64) | (b & 63_i64);
                }
                if cp < minimum {
                    cp = -1_i64;
                }
            } else if (eci == 25_i64) || (eci == 33_i64) {
                cp = -1_i64;
                if i < self.payload_length {
                    b = to_i64(&(to_i64(&(self.payload[crate::numeric::checked_scratch_index(i)]))));
                    cp = if eci == 25_i64 { (a << 8_i64) | b } else { a | (b << 8_i64) };
                    i += 1_i64;
                    if (55296_i64 <= cp) && (cp <= 56319_i64) {
                        if (i + 1_i64) >= self.payload_length {
                            cp = -1_i64;
                        } else {
                            a = to_i64(&(to_i64(&(self.payload[crate::numeric::checked_scratch_index(i)]))));
                            b = to_i64(&(to_i64(&(self.payload[crate::numeric::checked_scratch_index(i + 1_i64)]))));
                            let low: i64 = if eci == 25_i64 { (a << 8_i64) | b } else { a | (b << 8_i64) };
                            i += 2_i64;
                            if (low < 56320_i64) || (low > 57343_i64) {
                                cp = -1_i64;
                            } else {
                                cp = ((65536_i64 + ((cp - 55296_i64) * 1024_i64)) + low) - 56320_i64;
                            }
                        }
                    }
                }
            } else if (eci == 34_i64) || (eci == 35_i64) {
                cp = -1_i64;
                if (i + 2_i64) < self.payload_length {
                    b = to_i64(&(to_i64(&(self.payload[crate::numeric::checked_scratch_index(i)]))));
                    c = to_i64(&(to_i64(&(self.payload[crate::numeric::checked_scratch_index(i + 1_i64)]))));
                    d = to_i64(&(to_i64(&(self.payload[crate::numeric::checked_scratch_index(i + 2_i64)]))));
                    i += 3_i64;
                    cp = if eci == 34_i64 { (((a << 24_i64) | (b << 16_i64)) | (c << 8_i64)) | d } else { ((a | (b << 8_i64)) | (c << 16_i64)) | (d << 24_i64) };
                }
            } else if eci == 20_i64 {
                if (161_i64 <= a) && (a <= 223_i64) {
                    cp = (65377_i64 + a) - 161_i64;
                } else if a >= 128_i64 {
                    cp = -1_i64;
                    if i < self.payload_length {
                        b = to_i64(&(to_i64(&(self.payload[crate::numeric::checked_scratch_index(i)]))));
                        i += 1_i64;
                        let lead: i64 = if a < 224_i64 { a - 129_i64 } else { (a - 224_i64) + 31_i64 };
                        if (((129_i64 <= a) && (a <= 159_i64)) || ((224_i64 <= a) && (a <= 239_i64))) && ((64_i64 <= b) && (b <= 252_i64)) {
                            cp = qr_sjis(((lead * 189_i64) + b) - 64_i64);
                        }
                    }
                }
            } else if eci == 29_i64 {
                if a >= 128_i64 {
                    cp = -1_i64;
                    if i < self.payload_length {
                        b = to_i64(&(to_i64(&(self.payload[crate::numeric::checked_scratch_index(i)]))));
                        i += 1_i64;
                        if ((161_i64 <= a) && (a <= 247_i64)) && ((161_i64 <= b) && (b <= 254_i64)) {
                            cp = qr_gb2312((((a - 161_i64) * 94_i64) + b) - 161_i64);
                        }
                    }
                }
            } else if (eci == 28_i64) || (eci == 30_i64) || (eci == 31_i64) || (eci == 32_i64) {
                if a >= 128_i64 {
                    cp = -1_i64;
                    if i < self.payload_length {
                        b = to_i64(&(to_i64(&(self.payload[crate::numeric::checked_scratch_index(i)]))));
                        i += 1_i64;
                        if (eci == 32_i64) && ((48_i64 <= b) && (b <= 57_i64)) {
                            if (i + 1_i64) < self.payload_length {
                                c = to_i64(&(to_i64(&(self.payload[crate::numeric::checked_scratch_index(i)]))));
                                d = to_i64(&(to_i64(&(self.payload[crate::numeric::checked_scratch_index(i + 1_i64)]))));
                                i += 2_i64;
                                cp = dm_gb18030_quad(a, b, c, d);
                            }
                        } else {
                            cp = dm_byte_pair(eci, a, b);
                        }
                    }
                }
            } else if (eci != 1_i64) && (eci != 3_i64) {
                cp = dm_single_byte(eci, a);
            }
            if !self._emit(cp) {
                return false;
            }
        }
        { let __barry_value = self.payload_length; self._text_start = __barry_value; };
        return true;
    }

    /// Consume one corrected data codeword; return -1 and set a syntax error on truncation.
    pub fn _next(&mut self) -> i64 {
        if self._position >= self._data_count {
            { let __barry_value = 5_i64; self.error_code = __barry_value; };
            return -1_i64;
        }
        let value: i64 = to_i64(&(to_i64(&(self._data[crate::numeric::checked_scratch_index(self._position)]))));
        self._position += 1_i64;
        return value;
    }

    /// Consume and reverse Base256 position-dependent randomization; preserve the -1 truncation sentinel.
    pub fn _unrandomized(&mut self) -> i64 {
        let mut value: i64 = self._next();
        if value < 0_i64 {
            return -1_i64;
        }
        value -= ({ let __barry_left: i64 = 149_i64 * self._position; let __barry_right: i64 = 255_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) + 1_i64;
        return if value < 0_i64 { value + 256_i64 } else { value };
    }

    /// Parse C40, Text or X12 paired codewords, maintaining shift/upper state and validating unlatch/end conditions.
    pub fn _compact(&mut self, mode: i64) -> bool {
        let mut shift: i64 = 0_i64;
        let mut upper: bool = false;
        while self._position < self._data_count {
            if self._expired() {
                return false;
            }
            if to_i64(&(self._data[crate::numeric::checked_scratch_index(self._position)])) == 254_i64 {
                self._position += 1_i64;
                return ((shift == 0_i64) || (shift == 1_i64)) && (!upper);
            }
            if (self._data_count - self._position) == 1_i64 {
                return ((shift == 0_i64) || (shift == 1_i64)) && (!upper);
            }
            let a: i64 = self._next();
            let b: i64 = self._next();
            let combined: i64 = ((a << 8_i64) + b) - 1_i64;
            if (combined < 0_i64) || (combined >= 64000_i64) {
                return false;
            }
            for index in 0_i64..3_i64 {
                let value: i64 = if index == 0_i64 { { let __barry_left: i64 = combined; let __barry_right: i64 = 1600_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } } } else { if index == 1_i64 { { let __barry_left: i64 = { let __barry_left: i64 = combined; let __barry_right: i64 = 40_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }; let __barry_right: i64 = 40_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } } } else { { let __barry_left: i64 = combined; let __barry_right: i64 = 40_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } } } };
                let mut cp: i64 = -1_i64;
                if mode == 238_i64 {
                    if value == 0_i64 {
                        cp = 13_i64;
                    } else if value == 1_i64 {
                        cp = 42_i64;
                    } else if value == 2_i64 {
                        cp = 62_i64;
                    } else if value == 3_i64 {
                        cp = 32_i64;
                    } else if value < 14_i64 {
                        cp = value + 44_i64;
                    } else {
                        cp = value + 51_i64;
                    }
                } else if shift == 0_i64 {
                    if value < 3_i64 {
                        shift = value + 1_i64;
                        continue;
                    }
                    if value == 3_i64 {
                        cp = 32_i64;
                    } else if value < 14_i64 {
                        cp = value + 44_i64;
                    } else {
                        cp = value + (if mode == 239_i64 { 83_i64 } else { 51_i64 });
                    }
                } else if shift == 1_i64 {
                    if value > 31_i64 {
                        return false;
                    }
                    cp = value;
                    shift = 0_i64;
                } else if shift == 2_i64 {
                    shift = 0_i64;
                    if value < 15_i64 {
                        cp = value + 33_i64;
                    } else if value < 22_i64 {
                        cp = value + 43_i64;
                    } else if value < 27_i64 {
                        cp = value + 69_i64;
                    } else if value == 27_i64 {
                        if !self._separator() {
                            return false;
                        }
                        continue;
                    } else if value == 30_i64 {
                        if upper {
                            return false;
                        }
                        upper = true;
                        continue;
                    } else {
                        return false;
                    }
                } else {
                    if value > 31_i64 {
                        return false;
                    }
                    shift = 0_i64;
                    if mode == 230_i64 {
                        cp = value + 96_i64;
                    } else if value == 0_i64 {
                        cp = 96_i64;
                    } else if value <= 26_i64 {
                        cp = value + 64_i64;
                    } else {
                        cp = value + 96_i64;
                    }
                }
                if upper {
                    cp += 128_i64;
                    upper = false;
                }
                if !self._append(cp) {
                    return false;
                }
            }
        }
        return ((shift == 0_i64) || (shift == 1_i64)) && (!upper);
    }

    /// Unpack six-bit EDIFACT values and honor unlatch alignment before returning to ASCII mode.
    pub fn _edifact(&mut self) -> bool {
        while (self._data_count - self._position) > 2_i64 {
            if self._expired() {
                return false;
            }
            let start: i64 = self._position * 8_i64;
            for i in 0_i64..4_i64 {
                let bit: i64 = start + (i * 6_i64);
                let mut value: i64 = 0_i64;
                for j in 0_i64..6_i64 {
                    let address: i64 = bit + j;
                    value = (value << 1_i64) | ((to_i64(&(to_i64(&(self._data[crate::numeric::checked_scratch_index({ let __barry_left: i64 = address; let __barry_right: i64 = 8_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } })])))) >> (7_i64 - ({ let __barry_left: i64 = address; let __barry_right: i64 = 8_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }))) & 1_i64);
                }
                if value == 31_i64 {
                    { let __barry_value = { let __barry_left: i64 = (bit + 6_i64) + 7_i64; let __barry_right: i64 = 8_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }; self._position = __barry_value; };
                    return true;
                }
                if !self._append(value | (if value < 32_i64 { 64_i64 } else { 0_i64 })) {
                    return false;
                }
            }
            self._position += 3_i64;
        }
        return true;
    }

    /// Interpret ASCII, compact, Base256 and EDIFACT modes plus ECI/FNC1/macro/append headers; reject malformed lengths, padding and transitions.
    pub fn _parse(&mut self) -> bool {
        { let __barry_value = 0_i64; self._position = __barry_value; };
        { let __barry_value = 0_i64; self._text_start = __barry_value; };
        { let __barry_value = -1_i64; self._active_eci = __barry_value; };
        { let __barry_value = true; self._text_available = __barry_value; };
        let mut upper: bool = false;
        let mut first_data: i64 = 0_i64;
        let _i: i64;
        while self._position < self._data_count {
            if self._expired() {
                return false;
            }
            let position: i64 = self._position;
            let value: i64 = self._next();
            let a: i64;
            let b: i64;
            let indicator: i64;
            if upper {
                if (value < 1_i64) || (value > 128_i64) {
                    return false;
                }
                upper = false;
                if !self._append(value + 127_i64) {
                    return false;
                }
            } else if (1_i64 <= value) && (value <= 128_i64) {
                if !self._append(value - 1_i64) {
                    return false;
                }
            } else if value == 129_i64 {
                while self._position < self._data_count {
                    let mut expected: i64 = (129_i64 + ({ let __barry_left: i64 = 149_i64 * (self._position + 1_i64); let __barry_right: i64 = 253_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } })) + 1_i64;
                    if expected > 254_i64 {
                        expected -= 254_i64;
                    }
                    if self._next() != expected {
                        return false;
                    }
                }
                break;
            } else if (130_i64 <= value) && (value <= 229_i64) {
                let pair: i64 = value - 130_i64;
                if (!self._append(48_i64 + ({ let __barry_left: i64 = pair; let __barry_right: i64 = 10_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }))) || (!self._append(48_i64 + ({ let __barry_left: i64 = pair; let __barry_right: i64 = 10_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }))) {
                    return false;
                }
            } else if (value == 230_i64) || (value == 239_i64) || (value == 238_i64) {
                if !self._compact(value) {
                    return false;
                }
            } else if value == 231_i64 {
                let mut length: i64 = self._unrandomized();
                if length < 0_i64 {
                    return false;
                }
                if length == 0_i64 {
                    length = self._data_count - self._position;
                } else if length >= 250_i64 {
                    let second: i64 = self._unrandomized();
                    if second < 0_i64 {
                        return false;
                    }
                    length = ((length - 249_i64) * 250_i64) + second;
                }
                if length > (self._data_count - self._position) {
                    return false;
                }
                for _i in 0_i64..length {
                    let unrandomized: i64 = self._unrandomized();
                    if !self._append(unrandomized) {
                        return false;
                    }
                }
            } else if value == 232_i64 {
                if position == first_data {
                    { let __barry_value = true; self.gs1 = __barry_value; };
                    { let __barry_value = 1_i64; self.fnc1_position = __barry_value; };
                    first_data = -1_i64;
                } else if (first_data >= 0_i64) && (position == (first_data + 1_i64)) {
                    indicator = to_i64(&(to_i64(&(self._data[crate::numeric::checked_scratch_index(first_data)]))));
                    if ((66_i64 <= indicator) && (indicator <= 91_i64)) || ((98_i64 <= indicator) && (indicator <= 123_i64)) || ((130_i64 <= indicator) && (indicator <= 229_i64)) {
                        { let __barry_value = 2_i64; self.fnc1_position = __barry_value; };
                        { let __barry_value = indicator; self.application_indicator = __barry_value; };
                        first_data = -1_i64;
                    } else if !self._separator() {
                        return false;
                    }
                } else if !self._separator() {
                    return false;
                }
            } else if value == 233_i64 {
                if position != 0_i64 {
                    return false;
                }
                indicator = self._next();
                a = self._next();
                b = self._next();
                if (indicator < 1_i64) || (indicator > 254_i64) || (a < 1_i64) || (a > 254_i64) || (b < 1_i64) || (b > 254_i64) {
                    return false;
                }
                { let __barry_value = indicator >> 4_i64; self.sequence_index = __barry_value; };
                { let __barry_value = 17_i64 - (indicator & 15_i64); self.sequence_count = __barry_value; };
                { let __barry_value = ((a - 1_i64) * 254_i64) + b; self.sequence_file_id = __barry_value; };
                if (self.sequence_count < 2_i64) || (self.sequence_count > 16_i64) || (self.sequence_index >= self.sequence_count) {
                    return false;
                }
                first_data = 4_i64;
            } else if value == 234_i64 {
                if position != 0_i64 {
                    return false;
                }
                { let __barry_value = true; self.reader_programming = __barry_value; };
                first_data = -1_i64;
            } else if value == 235_i64 {
                upper = true;
            } else if (value == 236_i64) || (value == 237_i64) {
                if position != 0_i64 {
                    return false;
                }
                self.py_macro = value - 231_i64;
                if (!self._append(91_i64)) || (!self._append(41_i64)) || (!self._append(62_i64)) || (!self._append(30_i64)) || (!self._append(48_i64)) || (!self._append(48_i64 + self.py_macro)) || (!self._append(29_i64)) {
                    return false;
                }
                first_data = -1_i64;
            } else if value == 240_i64 {
                if !self._edifact() {
                    return false;
                }
            } else if value == 241_i64 {
                if !self._flush_text() {
                    return false;
                }
                a = self._next();
                if (a < 1_i64) || (a > 254_i64) {
                    return false;
                }
                let mut eci: i64 = a - 1_i64;
                if (a >= 128_i64) && (a <= 191_i64) {
                    b = self._next();
                    if (b < 1_i64) || (b > 254_i64) {
                        return false;
                    }
                    eci = (((a - 128_i64) * 254_i64) + b) + 126_i64;
                } else if a >= 192_i64 {
                    b = self._next();
                    let c: i64 = self._next();
                    if (a > 207_i64) || (b < 1_i64) || (b > 254_i64) || (c < 1_i64) || (c > 254_i64) {
                        return false;
                    }
                    eci = ((((a - 192_i64) * 64516_i64) + ((b - 1_i64) * 254_i64)) + c) + 16382_i64;
                }
                if eci > 999999_i64 {
                    return false;
                }
                { let __barry_value = eci; self.eci = __barry_value; };
                { let __barry_value = eci; self._active_eci = __barry_value; };
            } else {
                return false;
            }
        }
        if upper {
            return false;
        }
        if self.py_macro != 0_i64 {
            if !self._flush_text() {
                return false;
            }
            { let __barry_value = -1_i64; self._active_eci = __barry_value; };
            if (!self._append(30_i64)) || (!self._append(4_i64)) {
                return false;
            }
        }
        if !self._flush_text() {
            return false;
        }
        { let __barry_value = self._text_available; self.has_text = __barry_value; };
        if !self.has_text {
            for i in 0_i64..self.utf8_length {
                { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.utf8[__barry_index] = __barry_value; };
            }
            { let __barry_value = 0_i64; self.utf8_length = __barry_value; };
        }
        return true;
    }

    /// Decode a borrowed row-major module matrix for one of the 30 standard dimensions under an absolute deadline. False clears payload/metadata; error_code describes failure, complete distinguishes expiry. Panics after close.
    pub fn decode_matrix(&mut self, matrix: &[i64], rows: i64, columns: i64, deadline: f64) -> bool {
        self._reset_output();
        { let __barry_value = true; self.complete = __barry_value; };
        { let __barry_value = 0_i64; self.stop_code = __barry_value; };
        { let __barry_value = 0_i64; self.error_code = __barry_value; };
        { let __barry_value = deadline; self._deadline = __barry_value; };
        if self.closed {
            panic!("{}", "Data Matrix decoder is closed".to_string());
        }
        if self._expired() {
            return false;
        }
        let layout: i64 = dm_size_index(rows, columns);
        if (layout < 0_i64) || ((matrix.len() as i64) < (rows * columns)) {
            { let __barry_value = 1_i64; self.error_code = __barry_value; };
            return false;
        }
        let ec: i64 = dm_layout(layout, 6_i64);
        let capacity: i64 = dm_layout(layout, 2_i64);
        let maximum: i64 = dm_layout(layout, 5_i64);
        { let __barry_value = capacity + (({ let __barry_left: i64 = (capacity + maximum) - 1_i64; let __barry_right: i64 = maximum; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) * ec); self._total = __barry_value; };
        let mut success: bool = ({ let __barry_arg_1 = rows; let __barry_arg_2 = columns; let __barry_arg_3 = layout; self._load(&*matrix, __barry_arg_1, __barry_arg_2, __barry_arg_3) } && self._extract());
        if success {
            success = self._deinterleave(layout);
            if (!success) && (self.error_code == 0_i64) {
                { let __barry_value = 4_i64; self.error_code = __barry_value; };
            }
        }
        if success {
            success = self._parse();
            if (!success) && (self.error_code == 0_i64) {
                { let __barry_value = 5_i64; self.error_code = __barry_value; };
            }
        }
        if success && self._expired() {
            success = false;
        }
        if !success {
            if self.error_code == 0_i64 {
                { let __barry_value = 2_i64; self.error_code = __barry_value; };
            }
            self._reset_output();
            return false;
        }
        { let __barry_value = rows; self.rows = __barry_value; };
        { let __barry_value = columns; self.columns = __barry_value; };
        return true;
    }
}
