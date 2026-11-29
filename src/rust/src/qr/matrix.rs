// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//
//! QR decoding independent of image sampling. Physical format is established before selection or payload correction, with fixed-capacity scratch owned by the decoder.

// Model 2's existing layout, interleave and parser remain separate from the
// alternative layouts. All three share finite-field correction and UTF-8 output.
use crate::algorithm::*;
use crate::{QrSubtype, QrSubtypeSet};
use super::algebra::MAX_PARITY;

/// Physical format and structural evidence shared with the image frontend.
#[path = "physical.rs"]
pub(crate) mod physical;
#[path = "payload.rs"]
mod payload;

#[cfg(test)]
#[path = "physical_tests.rs"]
mod physical_tests;

/// Reusable QR decoder; buffers and metadata are overwritten on reuse.
#[derive(Debug)]
pub struct QrMatrixDecoder {
    /// Private finite-field correction backend; closed together with this decoder.
    pub _algebra: QRAlgebra,
    /// Reusable UTF-8 byte values stored in i64 slots; only utf8_length entries are active and reuse overwrites them.
    pub utf8: crate::buffers::I64Buffer,
    /// Reusable canonical-orientation module scratch.
    pub _cells: crate::buffers::I64Buffer,
    /// Function-module map: zero is payload; reserved entries store expected bit plus one.
    pub _function: crate::buffers::I64Buffer,
    /// Extracted interleaved byte-valued codewords in i64 slots.
    pub _words: crate::buffers::I64Buffer,
    /// Per-codeword erasure flags derived from unknown module observations.
    pub _unknown: crate::buffers::I64Buffer,
    /// Deinterleaved, corrected data bytes in i64 slots.
    pub _data: crate::buffers::I64Buffer,
    /// Current RS block, corrected in place before its data prefix is copied.
    pub _block: crate::buffers::I64Buffer,
    /// Codeword positions of erasures in the current RS block.
    pub _erasures: crate::buffers::I64Buffer,
    /// Reusable GF(256) syndrome vector.
    pub _syndrome: crate::buffers::I64Buffer,
    /// Reusable erasure-adjusted syndrome vector.
    pub _modified: crate::buffers::I64Buffer,
    /// Reusable combined error/erasure locator polynomial.
    pub _locator: crate::buffers::I64Buffer,
    /// Reusable erasure-only locator polynomial.
    pub _erase_locator: crate::buffers::I64Buffer,
    /// Previous locator polynomial used during recurrence updates.
    pub _previous: crate::buffers::I64Buffer,
    /// Saved polynomial coefficients while updating locator state.
    pub _saved: crate::buffers::I64Buffer,
    /// Located erroneous/erased codeword positions.
    pub _roots: crate::buffers::I64Buffer,
    /// Pending byte-mode segment run before ECI conversion to UTF-8.
    pub _bytes: crate::buffers::I64Buffer,
    /// Active UTF-8 output length in bytes, bounded by 8192; zero after reset.
    pub utf8_length: i64,
    /// Independently observed physical format ID; zero when no result is retained.
    pub(crate) subtype: i64,
    subtypes: QrSubtypeSet,
    /// Accepted QR version (1–40, or 1–4 for Micro QR).
    pub version: i64,
    /// Decoded level index: L/M/Q/H are 0–3; Micro M1 detection-only is 4.
    pub level: i64,
    /// Accepted data-mask number (0–7, or 0–3 for Micro QR).
    pub mask: i64,
    /// Number of nonzero codeword corrections across accepted RS blocks.
    pub corrected_codewords: i64,
    /// FNC1 mode marker: zero absent, with first/second-position headers distinguished by the parser.
    pub fnc1: i64,
    /// Second-position FNC1 application byte; -1 when absent.
    pub application_indicator: i64,
    /// Zero-based structured-append symbol index; -1 when absent.
    pub sequence_index: i64,
    /// Structured-append symbol count, 1–16 when present; this owner does not assemble the sequence.
    pub sequence_count: i64,
    /// Structured-append parity byte; -1 when absent.
    pub sequence_parity: i64,
    /// Accepted dihedral transform: low two bits select rotation and bit 2 selects reflection.
    pub orientation: i64,
    /// Whether accepted polarity reverses the input light/dark interpretation.
    pub inverted: bool,
    /// Whether work completed without deadline interruption; this is not a decode-success flag.
    pub complete: bool,
    /// Stop reason: zero is normal completion and one denotes deadline exhaustion.
    pub stop_code: i64,
    /// Decoder diagnostic category; zero after success, nonzero on rejection or interruption.
    pub error_code: i64,
    /// Active matrix side in modules.
    pub _size: i64,
    /// Version of the cached function-module layout.
    pub _layout_version: i64,
    /// Active reserved-module index count; negative means the cache must be rebuilt.
    pub _reserved_count: i64,
    /// Original absolute perf-counter deadline shared across matrix hypotheses and correction.
    pub _deadline: f64,
    /// Active corrected data-codeword count in bytes.
    pub _data_count: i64,
    /// MSB-first corrected-data bit cursor.
    pub _bit: i64,
    /// Active pending byte-run length in _bytes.
    pub _byte_count: i64,
    /// Current ECI assignment; -1 means no explicit ECI.
    pub _eci: i64,
    /// Number of nonzero corrections in the current block.
    pub _block_corrections: i64,
}

impl QrMatrixDecoder {
    /// Construct the owner and allocate its reusable scratch once; subsequent operations overwrite active prefixes.
    pub fn new() -> Self {
        let mut __field__algebra: QRAlgebra;
        let mut __field_utf8: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field__cells: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field__function: crate::buffers::I64Buffer = crate::buffers::empty_i64();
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
        let mut __field__bytes: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_utf8_length = 0;
        let mut __field_version = 0;
        let mut __field_level = 0;
        let mut __field_mask = 0;
        let mut __field_corrected_codewords = 0;
        let mut __field_fnc1 = 0;
        let mut __field_application_indicator = 0;
        let mut __field_sequence_index = 0;
        let mut __field_sequence_count = 0;
        let mut __field_sequence_parity = 0;
        let mut __field_orientation = 0;
        let mut __field_inverted = false;
        let mut __field_complete = false;
        let mut __field_stop_code = 0;
        let mut __field_error_code = 0;
        let mut __field__size = 0;
        let mut __field__layout_version = 0;
        let mut __field__reserved_count = 0;
        let mut __field__deadline = 0.0;
        let mut __field__data_count = 0;
        let mut __field__bit = 0;
        let mut __field__byte_count = 0;
        let mut __field__eci = 0;
        let mut __field__block_corrections = 0;
        '__ctor_12: {
            __field__algebra = QRAlgebra::new();
            __field_utf8 = crate::buffers::filled_i64(0_i64, usize::try_from(8192_i64).expect("negative capacity"));
            __field__cells = crate::buffers::filled_i64(0_i64, usize::try_from(31329_i64).expect("negative capacity"));
            __field__function = crate::buffers::filled_i64(0_i64, usize::try_from(31329_i64).expect("negative capacity"));
            __field__words = crate::buffers::filled_i64(0_i64, usize::try_from(3706_i64).expect("negative capacity"));
            __field__unknown = crate::buffers::filled_i64(0_i64, usize::try_from(3706_i64).expect("negative capacity"));
            __field__data = crate::buffers::filled_i64(0_i64, usize::try_from(2956_i64).expect("negative capacity"));
            __field__block = crate::buffers::filled_i64(0_i64, usize::try_from(255_i64).expect("negative capacity"));
            __field__erasures = crate::buffers::filled_i64(0_i64, usize::try_from(255_i64).expect("negative capacity"));
            __field__syndrome = crate::buffers::filled_i64(0, MAX_PARITY as usize);
            __field__modified = crate::buffers::filled_i64(0, MAX_PARITY as usize);
            __field__locator = crate::buffers::filled_i64(0, MAX_PARITY as usize + 1);
            __field__erase_locator = crate::buffers::filled_i64(0, MAX_PARITY as usize + 1);
            __field__previous = crate::buffers::filled_i64(0, MAX_PARITY as usize + 1);
            __field__saved = crate::buffers::filled_i64(0, MAX_PARITY as usize + 1);
            __field__roots = crate::buffers::filled_i64(0, MAX_PARITY as usize);
            __field__bytes = crate::buffers::filled_i64(0_i64, usize::try_from(2956_i64).expect("negative capacity"));
            __field_utf8_length = 0_i64;
            __field_version = 0_i64;
            __field_level = -1_i64;
            __field_mask = -1_i64;
            __field_corrected_codewords = 0_i64;
            __field_fnc1 = 0_i64;
            __field_application_indicator = -1_i64;
            __field_sequence_index = -1_i64;
            __field_sequence_count = 0_i64;
            __field_sequence_parity = -1_i64;
            __field_orientation = 0_i64;
            __field_inverted = false;
            __field_complete = true;
            __field_stop_code = 0_i64;
            __field_error_code = 0_i64;
            __field__size = 0_i64;
            __field__layout_version = 0_i64;
            __field__reserved_count = -1_i64;
            __field__deadline = 0.0_f64;
            __field__data_count = 0_i64;
            __field__bit = 0_i64;
            __field__byte_count = 0_i64;
            __field__eci = -1_i64;
            __field__block_corrections = 0_i64;
        }
        QrMatrixDecoder {
            _algebra: __field__algebra,
            utf8: __field_utf8,
            _cells: __field__cells,
            _function: __field__function,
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
            _bytes: __field__bytes,
            utf8_length: __field_utf8_length,
            subtype: 0,
            subtypes: QrSubtypeSet::ALL,
            version: __field_version,
            level: __field_level,
            mask: __field_mask,
            corrected_codewords: __field_corrected_codewords,
            fnc1: __field_fnc1,
            application_indicator: __field_application_indicator,
            sequence_index: __field_sequence_index,
            sequence_count: __field_sequence_count,
            sequence_parity: __field_sequence_parity,
            orientation: __field_orientation,
            inverted: __field_inverted,
            complete: __field_complete,
            stop_code: __field_stop_code,
            error_code: __field_error_code,
            _size: __field__size,
            _layout_version: __field__layout_version,
            _reserved_count: __field__reserved_count,
            _deadline: __field__deadline,
            _data_count: __field__data_count,
            _bit: __field__bit,
            _byte_count: __field__byte_count,
            _eci: __field__eci,
            _block_corrections: __field__block_corrections,
        }
    }

    /// Set admission policy without changing physical model detection.
    pub(crate) fn set_subtypes(&mut self, subtypes: QrSubtypeSet) {
        self.subtypes = subtypes;
    }

    /// Clear the previous UTF-8 prefix and reset payload metadata before another hypothesis.
    pub fn _reset_output(&mut self) {
        let mut i: i64 = 0_i64;
        while i < self.utf8_length {
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.utf8[__barry_index] = __barry_value; };
            i += 1_i64;
        }
        { let __barry_value = 0_i64; self.utf8_length = __barry_value; };
        self.subtype = 0;
        { let __barry_value = 0_i64; self.version = __barry_value; };
        { let __barry_value = -1_i64; self.level = __barry_value; };
        { let __barry_value = -1_i64; self.mask = __barry_value; };
        { let __barry_value = 0_i64; self.corrected_codewords = __barry_value; };
        { let __barry_value = 0_i64; self.fnc1 = __barry_value; };
        { let __barry_value = -1_i64; self.application_indicator = __barry_value; };
        { let __barry_value = -1_i64; self.sequence_index = __barry_value; };
        { let __barry_value = 0_i64; self.sequence_count = __barry_value; };
        { let __barry_value = -1_i64; self.sequence_parity = __barry_value; };
        { let __barry_value = 0_i64; self.orientation = __barry_value; };
        { let __barry_value = false; self.inverted = __barry_value; };
    }

    /// Close the backend and invalidate reusable output; this does not transfer any buffer to a caller.
    pub fn close(&mut self) {
        self._algebra.close();
        self._reset_output();
    }

    /// Check the original absolute perf-counter deadline and record incomplete/deadline status, rather than granting a fresh budget.
    pub fn _expired(&mut self) -> bool {
        if perf_counter() >= self._deadline {
            { let __barry_value = false; self.complete = __barry_value; };
            { let __barry_value = 1_i64; self.stop_code = __barry_value; };
            { let __barry_value = 9_i64; self.error_code = __barry_value; };
            return true;
        }
        return false;
    }

    /// Reserve module (x, y), storing expected bit plus one so zero continues to mean payload space.
    pub fn _mark(&mut self, x: i64, y: i64, expected: i64) {
        { let __barry_value = expected + 1_i64; let __barry_index = crate::numeric::checked_scratch_index((y * self._size) + x); self._function[__barry_index] = __barry_value; };
    }

    /// Build the version-specific function-module map, including finder, timing, alignment and metadata reservations.
    pub fn _layout(&mut self, version: i64) {
        if self._layout_version == version {
            return;
        }
        { let __barry_value = 0_i64; self._layout_version = __barry_value; };
        { let __barry_value = -1_i64; self._reserved_count = __barry_value; };
        let n: i64 = self._size;
        let mut i: i64 = 0_i64;
        while i < (n * n) {
            if (({ let __barry_left: i64 = i; let __barry_right: i64 = 1024_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && self._expired() {
                return;
            }
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self._function[__barry_index] = __barry_value; };
            i += 1_i64;
        }
        let mut finder: i64 = 0_i64;
        let mut dark: i64;
        let mut dx: i64;
        let mut dy: i64;
        while finder < 3_i64 {
            let mut ox: i64 = 0_i64;
            let mut oy: i64 = 0_i64;
            if finder == 1_i64 {
                ox = n - 7_i64;
            }
            if finder == 2_i64 {
                oy = n - 7_i64;
            }
            dy = -1_i64;
            while dy <= 7_i64 {
                dx = -1_i64;
                while dx <= 7_i64 {
                    let x: i64 = ox + dx;
                    let y: i64 = oy + dy;
                    if (x >= 0_i64) && (x < n) && (y >= 0_i64) && (y < n) {
                        dark = 0_i64;
                        if (dx >= 0_i64) && (dx <= 6_i64) && (dy >= 0_i64) && (dy <= 6_i64) {
                            if (dx == 0_i64) || (dx == 6_i64) || (dy == 0_i64) || (dy == 6_i64) || ((dx >= 2_i64) && (dx <= 4_i64) && (dy >= 2_i64) && (dy <= 4_i64)) {
                                dark = 1_i64;
                            }
                        }
                        self._mark(x, y, dark);
                    }
                    dx += 1_i64;
                }
                dy += 1_i64;
            }
            finder += 1_i64;
        }
        i = 8_i64;
        while i < (n - 8_i64) {
            self._mark(i, 6_i64, 1_i64 - ({ let __barry_left: i64 = i; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }));
            self._mark(6_i64, i, 1_i64 - ({ let __barry_left: i64 = i; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }));
            i += 1_i64;
        }
        if version > 1_i64 {
            let (centers, count) = physical::alignment_positions(version);
            let count = count as i64;
            let mut ay: i64 = 0_i64;
            while ay < count {
                let cy = centers[ay as usize];
                let mut ax: i64 = 0_i64;
                while ax < count {
                    let cx = centers[ax as usize];
                    if !(((ax == 0_i64) && (ay == 0_i64)) || ((ax == 0_i64) && (ay == (count - 1_i64))) || ((ay == 0_i64) && (ax == (count - 1_i64)))) {
                        dy = -2_i64;
                        while dy <= 2_i64 {
                            dx = -2_i64;
                            while dx <= 2_i64 {
                                dark = 0_i64;
                                if (dx == (-2_i64)) || (dx == 2_i64) || (dy == (-2_i64)) || (dy == 2_i64) || ((dx == 0_i64) && (dy == 0_i64)) {
                                    dark = 1_i64;
                                }
                                self._mark(cx + dx, cy + dy, dark);
                                dx += 1_i64;
                            }
                            dy += 1_i64;
                        }
                    }
                    ax += 1_i64;
                }
                ay += 1_i64;
            }
        }
        i = 0_i64;
        while i < 9_i64 {
            if i != 6_i64 {
                self._mark(8_i64, i, 2_i64);
                self._mark(i, 8_i64, 2_i64);
            }
            i += 1_i64;
        }
        i = 0_i64;
        while i < 8_i64 {
            self._mark((n - 1_i64) - i, 8_i64, 2_i64);
            if i < 7_i64 {
                self._mark(8_i64, (n - 1_i64) - i, 2_i64);
            }
            i += 1_i64;
        }
        self._mark(8_i64, n - 8_i64, 1_i64);
        if version >= 7_i64 {
            i = 0_i64;
            while i < 18_i64 {
                self._mark((n - 11_i64) + ({ let __barry_left: i64 = i; let __barry_right: i64 = 3_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }), { let __barry_left: i64 = i; let __barry_right: i64 = 3_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }, 2_i64);
                self._mark({ let __barry_left: i64 = i; let __barry_right: i64 = 3_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }, (n - 11_i64) + ({ let __barry_left: i64 = i; let __barry_right: i64 = 3_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }), 2_i64);
                i += 1_i64;
            }
        }
        { let __barry_value = version; self._layout_version = __barry_value; };
    }

    /// Cache the indices of reserved modules for fast rejection before loading payload cells.
    pub fn _reserved_indices(&mut self) -> bool {
        if self._reserved_count >= 0_i64 {
            return true;
        }
        let mut count: i64 = 0_i64;
        let mut i: i64 = 0_i64;
        while i < (self._size * self._size) {
            if (({ let __barry_left: i64 = i; let __barry_right: i64 = 1024_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && self._expired() {
                return false;
            }
            if to_i64(&(self._function[crate::numeric::checked_scratch_index(i)])) != 0_i64 {
                if count >= 2956_i64 {
                    { let __barry_value = 1_i64; self.error_code = __barry_value; };
                    return false;
                }
                { let __barry_value = i; let __barry_index = crate::numeric::checked_scratch_index(count); self._bytes[__barry_index] = __barry_value; };
                count += 1_i64;
            }
            i += 1_i64;
        }
        { let __barry_value = count; self._reserved_count = __barry_value; };
        return true;
    }

    /// Read a row-major module through rotation/reflection and polarity without modifying the caller's matrix; unknown cells remain unknown.
    pub fn _transformed(&self, matrix: &[i64], x: i64, y: i64, orientation: i64, polarity: i64) -> i64 {
        let n: i64 = self._size;
        let mut xx: i64 = x;
        let mut yy: i64 = y;
        if (orientation & 4_i64) != 0_i64 {
            xx = (n - 1_i64) - xx;
        }
        let rotation: i64 = orientation & 3_i64;
        if rotation == 1_i64 {
            xx = (n - 1_i64) - y;
            yy = x;
            if (orientation & 4_i64) != 0_i64 {
                xx = y;
            }
        } else if rotation == 2_i64 {
            xx = (n - 1_i64) - xx;
            yy = (n - 1_i64) - y;
        } else if rotation == 3_i64 {
            yy = (n - 1_i64) - x;
            xx = y;
            if (orientation & 4_i64) != 0_i64 {
                xx = (n - 1_i64) - y;
            }
        }
        let mut value: i64 = to_i64(&(matrix[crate::numeric::checked_scratch_index((yy * n) + xx)]));
        if value >= 0_i64 {
            value ^= polarity;
        }
        return value;
    }

    /// Load only function modules for an orientation/polarity hypothesis into reusable internal scratch.
    pub fn _load_reserved(&mut self, matrix: &[i64], orientation: i64, polarity: i64) -> bool {
        let n: i64 = self._size;
        let rotation: i64 = orientation & 3_i64;
        let mirrored: bool = (orientation & 4_i64) != 0_i64;
        let mut step: i64 = 1_i64;
        if rotation == 0_i64 {
            if mirrored {
                step = -1_i64;
            }
        } else if rotation == 1_i64 {
            step = n;
        } else if rotation == 2_i64 {
            if !mirrored {
                step = -1_i64;
            }
        } else {
            step = -n;
        }
        let mut position: i64 = 0_i64;
        let mut y: i64 = 0_i64;
        while y < n {
            if self._expired() {
                return false;
            }
            let row: i64 = y * n;
            let mut start: i64 = row;
            if rotation == 0_i64 {
                if mirrored {
                    start += n - 1_i64;
                }
            } else if rotation == 1_i64 {
                start = (n - 1_i64) - y;
                if mirrored {
                    start = y;
                }
            } else if rotation == 2_i64 {
                start = ((n - 1_i64) - y) * n;
                if !mirrored {
                    start += n - 1_i64;
                }
            } else {
                start = ((n - 1_i64) * n) + y;
                if mirrored {
                    start = ((((n - 1_i64) * n) + n) - 1_i64) - y;
                }
            }
            let end: i64 = row + n;
            while position < self._reserved_count {
                let index: i64 = to_i64(&(to_i64(&(self._bytes[crate::numeric::checked_scratch_index(position)]))));
                if index >= end {
                    break;
                }
                let mut value: i64 = to_i64(&(matrix[crate::numeric::checked_scratch_index(start + ((index - row) * step))]));
                if value >= 0_i64 {
                    value ^= polarity;
                }
                { let __barry_value = value; let __barry_index = crate::numeric::checked_scratch_index(index); self._cells[__barry_index] = __barry_value; };
                position += 1_i64;
            }
            y += 1_i64;
        }
        return true;
    }

    /// Load non-function modules after a hypothesis has passed its structural and metadata checks.
    pub fn _load_data(&mut self, matrix: &[i64], orientation: i64, polarity: i64) -> bool {
        let mut y: i64 = 0_i64;
        while y < self._size {
            if self._expired() {
                return false;
            }
            let mut x: i64 = 0_i64;
            while x < self._size {
                let index: i64 = (y * self._size) + x;
                if to_i64(&(self._function[crate::numeric::checked_scratch_index(index)])) == 0_i64 {
                    { let __barry_value = { let __barry_arg_1 = x; let __barry_arg_2 = y; let __barry_arg_3 = orientation; let __barry_arg_4 = polarity; self._transformed(&*matrix, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4) }; let __barry_index = crate::numeric::checked_scratch_index(index); self._cells[__barry_index] = __barry_value; };
                }
                x += 1_i64;
            }
            y += 1_i64;
        }
        return true;
    }

    /// Compare known reserved cells with expected patterns; missing observations are not silently counted as matches.
    pub fn _structure(&mut self) -> bool {
        let mut known: i64 = 0_i64;
        let mut errors: i64 = 0_i64;
        let mut position: i64 = 0_i64;
        let mut checkpoint: i64 = 0_i64;
        while position < self._reserved_count {
            let i: i64 = to_i64(&(to_i64(&(self._bytes[crate::numeric::checked_scratch_index(position)]))));
            while checkpoint <= i {
                if self._expired() {
                    return false;
                }
                checkpoint += 1024_i64;
            }
            let expected: i64 = to_i64(&(to_i64(&(self._function[crate::numeric::checked_scratch_index(i)]))));
            let value: i64 = to_i64(&(to_i64(&(self._cells[crate::numeric::checked_scratch_index(i)]))));
            if (expected > 0_i64) && (expected < 3_i64) && (value >= 0_i64) {
                known += 1_i64;
                if value != (expected - 1_i64) {
                    errors += 1_i64;
                    if (errors * 5_i64) > self._reserved_count {
                        break;
                    }
                }
            }
            position += 1_i64;
        }
        while checkpoint < (self._size * self._size) {
            if self._expired() {
                return false;
            }
            checkpoint += 1024_i64;
        }
        return (known >= 100_i64) && ((errors * 5_i64) <= known);
    }

    /// Locate a bit in either physical format/version copy; coordinates are module indices, not source pixels.
    pub fn _metadata_bit(&self, bit: i64, copy: i64, version_bits: bool) -> i64 {
        let n: i64 = self._size;
        let mut x: i64 = 8_i64;
        let mut y: i64 = 8_i64;
        if version_bits {
            x = (n - 11_i64) + ({ let __barry_left: i64 = bit; let __barry_right: i64 = 3_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } });
            y = { let __barry_left: i64 = bit; let __barry_right: i64 = 3_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
            if copy == 1_i64 {
                x = { let __barry_left: i64 = bit; let __barry_right: i64 = 3_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
                y = (n - 11_i64) + ({ let __barry_left: i64 = bit; let __barry_right: i64 = 3_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } });
            }
        } else if copy == 0_i64 {
            if bit <= 5_i64 {
                y = bit;
            } else if bit == 6_i64 {
                y = 7_i64;
            } else if bit == 7_i64 {
                y = 8_i64;
            } else if bit == 8_i64 {
                x = 7_i64;
            } else {
                x = 14_i64 - bit;
            }
        } else if bit < 8_i64 {
            x = (n - 1_i64) - bit;
        } else {
            y = (n - 15_i64) + bit;
        }
        return to_i64(&(to_i64(&(self._cells[crate::numeric::checked_scratch_index((y * n) + x)]))));
    }

    /// Enumerate legal BCH words using the mixed bound 2*errors + missing <= 6; return -1 for no match/expiry and -2 for ambiguity.
    pub fn _bch_copy(&mut self, copy: i64, version_bits: bool) -> i64 {
        let mut first: i64 = 0_i64;
        let mut end: i64 = 32_i64;
        let mut width: i64 = 15_i64;
        if version_bits {
            first = 7_i64;
            end = 41_i64;
            width = 18_i64;
        }
        let mut observed: i64 = 0_i64;
        let mut known: i64 = 0_i64;
        let mut missing: i64 = 0_i64;
        let mut invalid: i64 = 0_i64;
        let mut bit: i64 = 0_i64;
        if self._expired() {
            return -1_i64;
        }
        while bit < width {
            let value: i64 = self._metadata_bit(bit, copy, version_bits);
            if value < 0_i64 {
                missing += 1_i64;
            } else if (value == 0_i64) || (value == 1_i64) {
                known |= 1_i64 << bit;
                observed |= value << bit;
            } else {
                invalid += 1_i64;
            }
            bit += 1_i64;
        }
        let mut found: i64 = -1_i64;
        let mut candidate: i64 = first;
        while candidate < end {
            let mut word: i64 = 0_i64;
            if version_bits {
                word = barry_core__qr_bch(candidate, 12_i64, 7973_i64);
            } else {
                word = barry_core__qr_bch(candidate, 10_i64, 1335_i64) ^ 21522_i64;
            }
            let mut errors: i64 = invalid;
            if self._expired() {
                return -1_i64;
            }
            let mut different: i64 = (observed ^ word) & known;
            while different != 0_i64 {
                errors += 1_i64;
                different &= different - 1_i64;
            }
            if ((2_i64 * errors) + missing) <= 6_i64 {
                if found >= 0_i64 {
                    return -2_i64;
                }
                found = candidate;
            }
            candidate += 1_i64;
        }
        return found;
    }

    /// Reconcile both format copies and, for versions 7–40, verify version copies agree with the matrix dimensions.
    pub fn _metadata(&mut self, version: i64) -> bool {
        let mut a: i64 = self._bch_copy(0_i64, false);
        let mut b: i64 = self._bch_copy(1_i64, false);
        if (a == (-2_i64)) || (b == (-2_i64)) || ((a < 0_i64) && (b < 0_i64)) || ((a >= 0_i64) && (b >= 0_i64) && (a != b)) {
            return false;
        }
        if a < 0_i64 {
            a = b;
        }
        { let __barry_value = a & 7_i64; self.mask = __barry_value; };
        { let __barry_value = (a >> 3_i64) ^ 1_i64; self.level = __barry_value; };
        if version >= 7_i64 {
            a = self._bch_copy(0_i64, true);
            b = self._bch_copy(1_i64, true);
            if (a == (-2_i64)) || (b == (-2_i64)) || ((a < 0_i64) && (b < 0_i64)) || ((a >= 0_i64) && (a != version)) || ((b >= 0_i64) && (b != version)) {
                return false;
            }
        }
        return true;
    }

    /// Traverse alternating two-column stripes, skip timing column and function modules, remove the selected mask and flag a whole codeword erased if any bit is unknown. Remainder modules are not payload.
    pub fn _extract(&mut self, total: i64) -> bool {
        let mut i: i64 = 0_i64;
        while i < total {
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self._words[__barry_index] = __barry_value; };
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self._unknown[__barry_index] = __barry_value; };
            i += 1_i64;
        }
        let mut bit: i64 = 0_i64;
        let mut x: i64 = self._size - 1_i64;
        let mut upward: bool = true;
        while x > 0_i64 {
            if self._expired() {
                return false;
            }
            if x == 6_i64 {
                x -= 1_i64;
            }
            let mut row: i64 = 0_i64;
            while row < self._size {
                let mut y: i64 = row;
                if upward {
                    y = (self._size - 1_i64) - row;
                }
                let mut col: i64 = 0_i64;
                while col < 2_i64 {
                    let xx: i64 = x - col;
                    let index: i64 = (y * self._size) + xx;
                    if to_i64(&(self._function[crate::numeric::checked_scratch_index(index)])) == 0_i64 {
                        if bit < (total * 8_i64) {
                            let mut value: i64 = to_i64(&(to_i64(&(self._cells[crate::numeric::checked_scratch_index(index)]))));
                            if (value >= 0_i64) && barry_core__qr_mask(self.mask, xx, y) {
                                value ^= 1_i64;
                            }
                            if value < 0_i64 {
                                { let __barry_value = 1_i64; let __barry_index = crate::numeric::checked_scratch_index({ let __barry_left: i64 = bit; let __barry_right: i64 = 8_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }); self._unknown[__barry_index] = __barry_value; };
                                value = 0_i64;
                            }
                            { let __barry_value = (to_i64(&(to_i64(&(self._words[crate::numeric::checked_scratch_index({ let __barry_left: i64 = bit; let __barry_right: i64 = 8_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } })])))) << 1_i64) | value; let __barry_index = crate::numeric::checked_scratch_index({ let __barry_left: i64 = bit; let __barry_right: i64 = 8_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }); self._words[__barry_index] = __barry_value; };
                        }
                        bit += 1_i64;
                    }
                    col += 1_i64;
                }
                row += 1_i64;
            }
            upward = !upward;
            x -= 2_i64;
        }
        return (bit >= (total * 8_i64)) && (bit < ((total * 8_i64) + 8_i64));
    }

    /// Evaluate block syndromes through the algebra owner and propagate deadline status separately from a clean zero syndrome.
    pub fn _syndromes(&mut self, length: i64, ec: i64) -> bool {
        let status: i64 = { let __barry_arg_1 = length; let __barry_arg_2 = ec; let __barry_arg_4 = self._deadline; self._algebra.syndromes(&self._block, __barry_arg_1, __barry_arg_2, &mut self._syndrome, __barry_arg_4) };
        if status < 0_i64 {
            { let __barry_value = false; self.complete = __barry_value; };
            { let __barry_value = 1_i64; self.stop_code = __barry_value; };
            { let __barry_value = 9_i64; self.error_code = __barry_value; };
            return true;
        }
        return status != 0_i64;
    }

    /// Retain the existing Model 2 correction budget.
    pub fn _correct(&mut self, length: i64, ec: i64, erasures: i64) -> bool {
        self.correct_with_budget(length, ec, erasures, ec)
    }

    /// Correct one shortened GF(256) block. The caller can reserve additional
    /// parity for misdecode detection; all parity is used in the final check.
    fn correct_with_budget(&mut self, length: i64, ec: i64, erasures: i64, budget: i64) -> bool {
        self._block_corrections = 0;
        if erasures > budget {
            return false;
        }
        if !self._syndromes(length, ec) {
            return true;
        }
        if !self.complete || budget == 0 {
            return false;
        }
        let erasures = erasures as usize;
        let ec_words = ec as usize;
        self._erase_locator[..=ec_words].fill(0);
        self._locator[..=ec_words].fill(0);
        self._previous[..=ec_words].fill(0);
        self._erase_locator[0] = 1;
        for i in 0..erasures {
            let x = qr_gf_exp(length - 1 - self._erasures[i]);
            for j in (1..=i + 1).rev() {
                self._erase_locator[j] ^= barry_core__qr_mul(x, self._erase_locator[j - 1]);
            }
        }
        for k in erasures..ec_words {
            self._modified[k - erasures] = (0..=erasures).fold(0, |sum, j| {
                sum ^ barry_core__qr_mul(self._erase_locator[j], self._syndrome[k - j])
            });
        }

        // Berlekamp–Massey on the syndrome with the fixed erasures removed.
        self._locator[0] = 1;
        self._previous[0] = 1;
        let mut degree = 0;
        let mut shift = 1;
        let mut last = 1;
        for k in 0..ec_words - erasures {
            if self._expired() {
                return false;
            }
            let mut discrepancy = self._modified[k];
            for j in 1..=degree {
                discrepancy ^= barry_core__qr_mul(self._locator[j], self._modified[k - j]);
            }
            if discrepancy == 0 {
                shift += 1;
                continue;
            }
            let grow = 2 * degree <= k;
            if grow {
                self._saved[..=ec_words].copy_from_slice(&self._locator[..=ec_words]);
            }
            let factor = barry_core__qr_div(discrepancy, last);
            for j in shift..=ec_words {
                self._locator[j] ^= barry_core__qr_mul(factor, self._previous[j - shift]);
            }
            if grow {
                degree = k + 1 - degree;
                self._previous[..=ec_words].copy_from_slice(&self._saved[..=ec_words]);
                last = discrepancy;
                shift = 1;
            } else {
                shift += 1;
            }
        }
        if 2 * degree + erasures > budget as usize {
            return false;
        }
        self._saved[..=degree].copy_from_slice(&self._locator[..=degree]);
        self._locator[..=degree + erasures].fill(0);
        for i in 0..=degree {
            for j in 0..=erasures {
                self._locator[i + j] ^= barry_core__qr_mul(self._saved[i], self._erase_locator[j]);
            }
        }
        degree += erasures;
        let roots = self._algebra.roots(&self._locator, degree as i64, length, &mut self._roots, self._deadline);
        if roots != degree as i64 {
            self._expired();
            return false;
        }
        let Some(changed) = self._algebra.magnitudes(
            &mut self._block, length, &self._locator, &self._syndrome,
            &self._roots[..degree], &mut self._modified, self._deadline,
        ) else {
            self._expired();
            return false;
        };
        self._block_corrections = changed;
        !self._syndromes(length, ec)
    }

    /// Unpack short/long block layout, gather each block with its erasure positions, correct it and concatenate only data codewords.
    pub fn _deinterleave(&mut self, layout: i64) -> bool {
        let ec: i64 = layout & 31_i64;
        let blocks: i64 = (layout >> 5_i64) & 127_i64;
        let short_blocks: i64 = (layout >> 12_i64) & 127_i64;
        let short_data: i64 = layout >> 19_i64;
        let data_total: i64 = ((blocks * short_data) + blocks) - short_blocks;
        let mut block: i64 = 0_i64;
        let mut output: i64 = 0_i64;
        let mut corrections: i64 = 0_i64;
        while block < blocks {
            if self._expired() {
                return false;
            }
            let mut data: i64 = short_data;
            if block >= short_blocks {
                data += 1_i64;
            }
            let mut erasures: i64 = 0_i64;
            let mut j: i64 = 0_i64;
            while j < (data + ec) {
                let mut source: i64 = 0_i64;
                if j < short_data {
                    source = (j * blocks) + block;
                } else if j < data {
                    source = ((short_data * blocks) + block) - short_blocks;
                } else {
                    source = (data_total + ((j - data) * blocks)) + block;
                }
                { let __barry_value = to_i64(&(self._words[crate::numeric::checked_scratch_index(source)])); let __barry_index = crate::numeric::checked_scratch_index(j); self._block[__barry_index] = __barry_value; };
                if to_i64(&(self._unknown[crate::numeric::checked_scratch_index(source)])) != 0_i64 {
                    { let __barry_value = j; let __barry_index = crate::numeric::checked_scratch_index(erasures); self._erasures[__barry_index] = __barry_value; };
                    erasures += 1_i64;
                }
                j += 1_i64;
            }
            if !self._correct(data + ec, ec, erasures) {
                return false;
            }
            corrections += self._block_corrections;
            j = 0_i64;
            while j < data {
                { let __barry_value = to_i64(&(self._block[crate::numeric::checked_scratch_index(j)])); let __barry_index = crate::numeric::checked_scratch_index(output); self._data[__barry_index] = __barry_value; };
                output += 1_i64;
                j += 1_i64;
            }
            block += 1_i64;
        }
        { let __barry_value = output; self._data_count = __barry_value; };
        { let __barry_value = corrections; self.corrected_codewords = __barry_value; };
        return true;
    }

    /// Read width bits MSB first from corrected data; return -1 and record a parse error if the requested span exceeds available bytes.
    pub fn _read(&mut self, width: i64) -> i64 {
        if (width < 0_i64) || ((self._bit + width) > (self._data_count * 8_i64)) {
            { let __barry_value = 5_i64; self.error_code = __barry_value; };
            return -1_i64;
        }
        let mut value: i64 = 0_i64;
        let mut i: i64 = 0_i64;
        while i < width {
            value = (value << 1_i64) | ((to_i64(&(to_i64(&(self._data[crate::numeric::checked_scratch_index({ let __barry_left: i64 = self._bit; let __barry_right: i64 = 8_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } })])))) >> (7_i64 - ({ let __barry_left: i64 = self._bit; let __barry_right: i64 = 8_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }))) & 1_i64);
            self._bit += 1_i64;
            i += 1_i64;
        }
        return value;
    }

    /// Encode one valid Unicode scalar into bounded UTF-8 output; reject invalid scalars, overflow and deadline expiry.
    pub fn _emit(&mut self, cp: i64) -> bool {
        if (({ let __barry_left: i64 = self.utf8_length; let __barry_right: i64 = 64_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && self._expired() {
            return false;
        }
        if (cp < 0_i64) || (cp > 1114111_i64) || ((cp >= 55296_i64) && (cp <= 57343_i64)) {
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
        let mut i: i64 = width - 1_i64;
        let mut value: i64 = cp;
        while i > 0_i64 {
            { let __barry_value = 128_i64 | (value & 63_i64); let __barry_index = crate::numeric::checked_scratch_index(self.utf8_length + i); self.utf8[__barry_index] = __barry_value; };
            value >>= 6_i64;
            i -= 1_i64;
        }
        let mut prefix: i64 = 0_i64;
        if width == 2_i64 {
            prefix = 192_i64;
        }
        if width == 3_i64 {
            prefix = 224_i64;
        }
        if width == 4_i64 {
            prefix = 240_i64;
        }
        { let __barry_value = prefix | value; let __barry_index = crate::numeric::checked_scratch_index(self.utf8_length); self.utf8[__barry_index] = __barry_value; };
        self.utf8_length += width;
        return true;
    }

    /// Validate the pending byte run as strict UTF-8, excluding overlong forms, surrogates and values above Unicode range.
    pub fn _utf8_valid(&self) -> bool {
        let mut i: i64 = 0_i64;
        while i < self._byte_count {
            let a: i64 = to_i64(&(to_i64(&(self._bytes[crate::numeric::checked_scratch_index(i)]))));
            let mut width: i64 = 1_i64;
            let mut cp: i64 = a;
            let mut minimum: i64 = 0_i64;
            if (a >= 194_i64) && (a <= 223_i64) {
                width = 2_i64;
                cp = a & 31_i64;
                minimum = 128_i64;
            } else if (a >= 224_i64) && (a <= 239_i64) {
                width = 3_i64;
                cp = a & 15_i64;
                minimum = 2048_i64;
            } else if (a >= 240_i64) && (a <= 244_i64) {
                width = 4_i64;
                cp = a & 7_i64;
                minimum = 65536_i64;
            } else if a >= 128_i64 {
                return false;
            }
            if (i + width) > self._byte_count {
                return false;
            }
            let mut j: i64 = 1_i64;
            while j < width {
                let b: i64 = to_i64(&(to_i64(&(self._bytes[crate::numeric::checked_scratch_index(i + j)]))));
                if (b < 128_i64) || (b > 191_i64) {
                    return false;
                }
                cp = (cp << 6_i64) | (b & 63_i64);
                j += 1_i64;
            }
            if (cp < minimum) || (cp > 1114111_i64) || ((cp >= 55296_i64) && (cp <= 57343_i64)) {
                return false;
            }
            i += width;
        }
        return true;
    }

    /// Convert the pending byte-mode run under its ECI. Unmarked runs prefer valid UTF-8, otherwise Latin-1; explicit encodings are validated rather than replaced.
    pub fn _flush_bytes(&mut self) -> bool {
        if self._byte_count == 0_i64 {
            return true;
        }
        let mut eci: i64 = self._eci;
        if eci == (-1_i64) {
            eci = 3_i64;
            if self._utf8_valid() {
                eci = 26_i64;
            }
        }
        let mut i: i64;
        if eci == 26_i64 {
            if !self._utf8_valid() {
                { let __barry_value = 7_i64; self.error_code = __barry_value; };
                return false;
            }
            if (self.utf8_length + self._byte_count) > 8192_i64 {
                { let __barry_value = 8_i64; self.error_code = __barry_value; };
                return false;
            }
            i = 0_i64;
            while i < self._byte_count {
                if (({ let __barry_left: i64 = i; let __barry_right: i64 = 64_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && self._expired() {
                    return false;
                }
                { let __barry_value = to_i64(&(self._bytes[crate::numeric::checked_scratch_index(i)])); let __barry_index = crate::numeric::checked_scratch_index(self.utf8_length); self.utf8[__barry_index] = __barry_value; };
                self.utf8_length += 1_i64;
                i += 1_i64;
            }
        } else {
            i = 0_i64;
            while i < self._byte_count {
                let a: i64 = to_i64(&(to_i64(&(self._bytes[crate::numeric::checked_scratch_index(i)]))));
                i += 1_i64;
                let mut cp: i64 = a;
                let b: i64;
                if eci == 27_i64 {
                    if a > 127_i64 {
                        cp = -1_i64;
                    }
                } else if eci == 25_i64 {
                    cp = -1_i64;
                    if i < self._byte_count {
                        cp = (a << 8_i64) | to_i64(&(to_i64(&(self._bytes[crate::numeric::checked_scratch_index(i)]))));
                        i += 1_i64;
                        if (cp >= 55296_i64) && (cp <= 56319_i64) {
                            if (i + 1_i64) >= self._byte_count {
                                cp = -1_i64;
                            } else {
                                let low: i64 = (to_i64(&(to_i64(&(self._bytes[crate::numeric::checked_scratch_index(i)])))) << 8_i64) | to_i64(&(to_i64(&(self._bytes[crate::numeric::checked_scratch_index(i + 1_i64)]))));
                                i += 2_i64;
                                if (low < 56320_i64) || (low > 57343_i64) {
                                    cp = -1_i64;
                                } else {
                                    cp = ((65536_i64 + ((cp - 55296_i64) * 1024_i64)) + low) - 56320_i64;
                                }
                            }
                        }
                    }
                } else if eci == 20_i64 {
                    if (a >= 161_i64) && (a <= 223_i64) {
                        cp = (65377_i64 + a) - 161_i64;
                    } else if a >= 128_i64 {
                        cp = -1_i64;
                        if i < self._byte_count {
                            b = to_i64(&(to_i64(&(self._bytes[crate::numeric::checked_scratch_index(i)]))));
                            i += 1_i64;
                            let mut lead: i64 = a - 129_i64;
                            if a >= 224_i64 {
                                lead = (a - 224_i64) + 31_i64;
                            }
                            if (((a >= 129_i64) && (a <= 159_i64)) || ((a >= 224_i64) && (a <= 239_i64))) && (b >= 64_i64) && (b <= 252_i64) {
                                cp = qr_sjis(((lead * 189_i64) + b) - 64_i64);
                            }
                        }
                    }
                } else if eci == 29_i64 {
                    if a >= 128_i64 {
                        cp = -1_i64;
                        if i < self._byte_count {
                            b = to_i64(&(to_i64(&(self._bytes[crate::numeric::checked_scratch_index(i)]))));
                            i += 1_i64;
                            if (a >= 161_i64) && (a <= 247_i64) && (b >= 161_i64) && (b <= 254_i64) {
                                cp = qr_gb2312((((a - 161_i64) * 94_i64) + b) - 161_i64);
                            }
                        }
                    }
                }
                if !self._emit(cp) {
                    return false;
                }
            }
        }
        { let __barry_value = 0_i64; self._byte_count = __barry_value; };
        return true;
    }

    /// Interpret mode/count fields and accumulate byte runs across adjacent byte segments. Flush at mode/ECI boundaries; enforce header ordering, FNC1 substitution and structured-append metadata without assembling other symbols.
    pub fn _parse(&mut self, version: i64) -> bool {
        { let __barry_value = -1_i64; self._reserved_count = __barry_value; };
        { let __barry_value = 0_i64; self._bit = __barry_value; };
        { let __barry_value = 0_i64; self._byte_count = __barry_value; };
        { let __barry_value = -1_i64; self._eci = __barry_value; };
        let mut data_seen: bool = false;
        let mut header_seen: bool = false;
        let mut group: i64 = 0_i64;
        if version >= 10_i64 {
            group = 1_i64;
        }
        if version >= 27_i64 {
            group = 2_i64;
        }
        while (self._bit + 4_i64) <= (self._data_count * 8_i64) {
            if self._expired() {
                return false;
            }
            let mode: i64 = self._read(4_i64);
            if (mode != 4_i64) && (!self._flush_bytes()) {
                return false;
            }
            if mode == 0_i64 {
                return !self._expired();
            }
            if mode == 3_i64 {
                if data_seen || header_seen || (self.sequence_index >= 0_i64) {
                    return false;
                }
                { let __barry_value = self._read(4_i64); self.sequence_index = __barry_value; };
                { let __barry_value = self._read(4_i64) + 1_i64; self.sequence_count = __barry_value; };
                { let __barry_value = self._read(8_i64); self.sequence_parity = __barry_value; };
                if (self.sequence_parity < 0_i64) || (self.sequence_index >= self.sequence_count) {
                    return false;
                }
                continue;
            }
            if (mode == 5_i64) || (mode == 9_i64) {
                if data_seen || header_seen {
                    return false;
                }
                header_seen = true;
                { let __barry_value = 1_i64; self.fnc1 = __barry_value; };
                if mode == 9_i64 {
                    { let __barry_value = 2_i64; self.fnc1 = __barry_value; };
                    { let __barry_value = self._read(8_i64); self.application_indicator = __barry_value; };
                    if (!((self.application_indicator >= 0_i64) && (self.application_indicator <= 99_i64))) && (!((self.application_indicator >= 165_i64) && (self.application_indicator <= 190_i64))) && (!((self.application_indicator >= 197_i64) && (self.application_indicator <= 222_i64))) {
                        return false;
                    }
                }
                continue;
            }
            let mut a: i64;
            let mut b: i64;
            if mode == 7_i64 {
                header_seen = true;
                a = self._read(8_i64);
                let mut eci: i64 = a;
                if a < 0_i64 {
                    return false;
                }
                if (a & 128_i64) != 0_i64 {
                    if (a & 192_i64) == 128_i64 {
                        b = self._read(8_i64);
                        if b < 0_i64 {
                            return false;
                        }
                        eci = ((a & 63_i64) << 8_i64) | b;
                    } else if (a & 224_i64) == 192_i64 {
                        b = self._read(16_i64);
                        if b < 0_i64 {
                            return false;
                        }
                        eci = ((a & 31_i64) << 16_i64) | b;
                    } else {
                        return false;
                    }
                }
                if (eci != 1_i64) && (eci != 3_i64) && (eci != 20_i64) && (eci != 25_i64) && (eci != 26_i64) && (eci != 27_i64) && (eci != 29_i64) {
                    { let __barry_value = 6_i64; self.error_code = __barry_value; };
                    return false;
                }
                { let __barry_value = eci; self._eci = __barry_value; };
                continue;
            }
            data_seen = true;
            header_seen = true;
            let mut width: i64 = 0_i64;
            if mode == 1_i64 {
                width = 10_i64 + (group * 2_i64);
            } else if mode == 2_i64 {
                width = 9_i64 + (group * 2_i64);
            } else if mode == 4_i64 {
                width = 8_i64;
                if group > 0_i64 {
                    width = 16_i64;
                }
            } else if (mode == 8_i64) || (mode == 13_i64) {
                if (mode == 13_i64) && (self._read(4_i64) != 1_i64) {
                    return false;
                }
                width = 8_i64 + (group * 2_i64);
            } else {
                return false;
            }
            let mut count: i64 = self._read(width);
            if count < 0_i64 {
                return false;
            }
            let mut bits: i64;
            let mut bound: i64;
            let mut cp: i64;
            let mut value: i64;
            if mode == 4_i64 {
                if (count > (2956_i64 - self._byte_count)) || ((count * 8_i64) > ((self._data_count * 8_i64) - self._bit)) {
                    return false;
                }
                let mut i: i64 = 0_i64;
                while i < count {
                    if (({ let __barry_left: i64 = i; let __barry_right: i64 = 32_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && self._expired() {
                        return false;
                    }
                    { let __barry_value = self._read(8_i64); let __barry_index = crate::numeric::checked_scratch_index(self._byte_count); self._bytes[__barry_index] = __barry_value; };
                    self._byte_count += 1_i64;
                    i += 1_i64;
                }
            } else if mode == 1_i64 {
                while count > 0_i64 {
                    let mut digits: i64 = 3_i64;
                    bits = 10_i64;
                    bound = 1000_i64;
                    if count == 1_i64 {
                        digits = 1_i64;
                        bits = 4_i64;
                        bound = 10_i64;
                    } else if count == 2_i64 {
                        digits = 2_i64;
                        bits = 7_i64;
                        bound = 100_i64;
                    }
                    value = self._read(bits);
                    if (value < 0_i64) || (value >= bound) {
                        return false;
                    }
                    let mut divisor: i64 = 1_i64;
                    if digits == 3_i64 {
                        divisor = 100_i64;
                    }
                    if digits == 2_i64 {
                        divisor = 10_i64;
                    }
                    while divisor > 0_i64 {
                        if !self._emit(48_i64 + ({ let __barry_left: i64 = value; let __barry_right: i64 = divisor; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } })) {
                            return false;
                        }
                        value = { let __barry_left: i64 = value; let __barry_right: i64 = divisor; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
                        divisor = { let __barry_left: i64 = divisor; let __barry_right: i64 = 10_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
                    }
                    count -= digits;
                }
            } else if mode == 2_i64 {
                let mut pending_percent: bool = false;
                while count > 0_i64 {
                    let mut pair: i64 = 1_i64;
                    bits = 6_i64;
                    bound = 45_i64;
                    if count >= 2_i64 {
                        pair = 2_i64;
                        bits = 11_i64;
                        bound = 2025_i64;
                    }
                    value = self._read(bits);
                    if (value < 0_i64) || (value >= bound) {
                        return false;
                    }
                    let mut j: i64 = 0_i64;
                    while j < pair {
                        let mut symbol: i64 = value;
                        if (pair == 2_i64) && (j == 0_i64) {
                            symbol = { let __barry_left: i64 = value; let __barry_right: i64 = 45_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
                        } else if pair == 2_i64 {
                            symbol = { let __barry_left: i64 = value; let __barry_right: i64 = 45_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
                        }
                        cp = barry_core__qr_alpha(symbol);
                        if (self.fnc1 != 0_i64) && (cp == 37_i64) {
                            if pending_percent {
                                if !self._emit(37_i64) {
                                    return false;
                                }
                                pending_percent = false;
                            } else {
                                pending_percent = true;
                            }
                        } else {
                            if pending_percent && (!self._emit(29_i64)) {
                                return false;
                            }
                            pending_percent = false;
                            if !self._emit(cp) {
                                return false;
                            }
                        }
                        j += 1_i64;
                    }
                    count -= pair;
                }
                if pending_percent && (!self._emit(29_i64)) {
                    return false;
                }
            } else {
                while count > 0_i64 {
                    value = self._read(13_i64);
                    if value < 0_i64 {
                        return false;
                    }
                    cp = -1_i64;
                    let mut encoded: i64;
                    if mode == 8_i64 {
                        encoded = (({ let __barry_left: i64 = value; let __barry_right: i64 = 192_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) * 256_i64) + ({ let __barry_left: i64 = value; let __barry_right: i64 = 192_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } });
                        if encoded < 7936_i64 {
                            encoded += 33088_i64;
                        } else {
                            encoded += 49472_i64;
                        }
                        a = encoded >> 8_i64;
                        b = encoded & 255_i64;
                        let mut lead: i64 = a - 129_i64;
                        if a >= 224_i64 {
                            lead = (a - 224_i64) + 31_i64;
                        }
                        if (((a >= 129_i64) && (a <= 159_i64)) || ((a >= 224_i64) && (a <= 239_i64))) && (b >= 64_i64) && (b <= 252_i64) {
                            cp = qr_sjis(((lead * 189_i64) + b) - 64_i64);
                        }
                    } else {
                        encoded = (({ let __barry_left: i64 = value; let __barry_right: i64 = 96_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) * 256_i64) + ({ let __barry_left: i64 = value; let __barry_right: i64 = 96_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } });
                        if encoded < 2560_i64 {
                            encoded += 41377_i64;
                        } else {
                            encoded += 42657_i64;
                        }
                        a = encoded >> 8_i64;
                        b = encoded & 255_i64;
                        if (a >= 161_i64) && (a <= 247_i64) && (b >= 161_i64) && (b <= 254_i64) {
                            cp = qr_gb2312((((a - 161_i64) * 94_i64) + b) - 161_i64);
                        }
                    }
                    if !self._emit(cp) {
                        return false;
                    }
                    count -= 1_i64;
                }
            }
        }
        while self._bit < (self._data_count * 8_i64) {
            if self._read(1_i64) != 0_i64 {
                return false;
            }
        }
        if !self._flush_bytes() {
            return false;
        }
        return !self._expired();
    }

    /// Decode a borrowed row-major QR matrix using -1 for unknown, 0 for
    /// light, 1 for dark. All hypotheses, correction and parsing retain the
    /// caller's original deadline. Copy successful output before reuse.
    pub fn decode_matrix(&mut self, matrix: &[i64], size: i64, deadline: f64) -> bool {
        self._reset_output();
        self.complete = true;
        self.stop_code = 0;
        self.error_code = 1;
        self._deadline = deadline;
        let micro = (11..=17).contains(&size) && size % 2 == 1;
        let full = (21..=177).contains(&size) && size % 4 == 1;
        if !micro && !full || matrix.len() < (size * size) as usize {
            return false;
        }
        self._size = size;
        let matrix = &matrix[..(size * size) as usize];
        for row in matrix.chunks_exact(size as usize) {
            if self._expired() || row.iter().any(|value| !(-1..=1).contains(value)) {
                return false;
            }
        }

        // Sizes beyond Annex M's version 14 have no Model 1 counterpart.
        if size > 73 {
            return self.decode_large_model2(matrix, (size - 17) / 4);
        }

        self.error_code = 2;
        let poses;
        let slots: &[usize] = if micro {
            &[0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15]
        } else {
            let Some(pair) = self.full_pose_slots(matrix) else { return false };
            poses = pair;
            &poses
        };
        let mut headers = [None; 16];
        let mut best: Option<(usize, physical::Header)> = None;
        let mut tied = false;
        let version = if micro { (size - 9) / 2 } else { (size - 17) / 4 };
        for &slot in slots {
            if self._expired() {
                return false;
            }
            let (rotation, polarity) = (slot as i64 / 2, slot as i64 % 2);
            let cell = |x, y| self._transformed(matrix, x, y, rotation, polarity);
            let header = if micro {
                physical::micro_header(size, cell).filter(|_| physical::micro_anchors(size, cell))
            } else {
                physical::full_header(size, cell).filter(|h| match h.subtype {
                    QrSubtype::Model2 => version < 7 || physical::model2_version(size, cell),
                    QrSubtype::Model1 => {
                        let (known, errors) = physical::model1_extensions(size, cell);
                        let fixed_cells = 4 + 16 * (version / 2);
                        known * 2 >= fixed_cells && (errors <= 1 || errors * 4 <= known)
                    }
                    QrSubtype::MicroQr => false,
                })
            };
            let Some(header) = header else { continue };
            headers[slot] = Some(header);
            if best.is_none_or(|(_, current)| header.cost < current.cost) {
                best = Some((slot, header));
                tied = false;
            } else if best.is_some_and(|(_, current)| {
                header.cost == current.cost && (header.subtype != current.subtype || micro && header != current)
            }) {
                tied = true;
            }
        }
        if self._expired() {
            return false;
        }
        let Some((best_slot, header)) = best else { return false };
        self.error_code = 3;
        if tied || !self.subtypes.contains(header.subtype) {
            return false;
        }
        let mut diagnostic = 3;
        for slot in std::iter::once(best_slot).chain(slots.iter().copied().filter(|&slot| slot != best_slot)) {
            let Some(candidate) = headers[slot] else { continue };
            if candidate.subtype != header.subtype || micro && candidate != header {
                continue;
            }
            self._reset_output();
            if self._expired() {
                return false;
            }
            let (orientation, polarity) = (slot as i64 / 2, slot as i64 % 2);
            // A reflected format of the same full model may look closer
            // before decoding. Preserve both within that physical model;
            // syndrome and payload checks arbitrate, never caller selection.
            let ok = match candidate.subtype {
                QrSubtype::Model2 => self.try_model2(matrix, version, orientation, polarity, Some(candidate.value)),
                _ => self.alternate_payload(matrix, candidate, orientation, polarity),
            };
            if ok {
                self.accept_result(header.subtype, version, orientation, polarity);
                return true;
            }
            diagnostic = diagnostic.max(self.error_code);
            if !self.complete {
                break;
            }
        }
        self._reset_output();
        self.error_code = diagnostic;
        false
    }

    /// Establish the omitted finder corner before looking at BCH distances.
    /// Transpose keeps the same finder/timing layout, so both handednesses
    /// survive. A rotated view of the fourth corner cannot outvote the
    /// genuine pose by chance resemblance to a short BCH word.
    fn full_pose_slots(&mut self, matrix: &[i64]) -> Option<[usize; 2]> {
        let mut best = None;
        let mut tied = false;
        for rotation in 0..4 {
            for polarity in 0..2 {
                if self._expired() {
                    return None;
                }
                let cell = |x, y| self._transformed(matrix, x, y, rotation, polarity);
                let Some(cost) = physical::full_anchor_cost(self._size, cell) else { continue };
                if best.is_none_or(|(_, _, current)| cost < current) {
                    best = Some((rotation, polarity, cost));
                    tied = false;
                } else if best.is_some_and(|(_, _, current)| cost == current) {
                    tied = true;
                }
            }
        }
        let (rotation, polarity, _) = best?;
        if tied {
            return None;
        }
        // Transform 5 interchanges x/y in `_transformed`; compose it with
        // the chosen proper rotation to obtain the reflected orientation.
        let reflected = (5 - rotation) % 4 + 4;
        Some([(rotation * 2 + polarity) as usize, (reflected * 2 + polarity) as usize])
    }

    fn accept_result(&mut self, subtype: QrSubtype, version: i64, orientation: i64, polarity: i64) {
        self.subtype = subtype as i64;
        self.version = version;
        self.orientation = orientation;
        self.inverted = polarity != 0;
        self.error_code = 0;
    }

    fn decode_large_model2(&mut self, matrix: &[i64], version: i64) -> bool {
        let mut diagnostic = 2;
        for orientation in 0..8 {
            for polarity in 0..2 {
                self._reset_output();
                if self.try_model2(matrix, version, orientation, polarity, None) {
                    self.accept_result(QrSubtype::Model2, version, orientation, polarity);
                    return true;
                }
                diagnostic = diagnostic.max(self.error_code);
                if !self.complete {
                    self._reset_output();
                    return false;
                }
            }
        }
        self._reset_output();
        self.error_code = diagnostic;
        false
    }

    fn try_model2(&mut self, matrix: &[i64], version: i64, orientation: i64, polarity: i64, format: Option<i64>) -> bool {
        self.error_code = 2;
        self._layout(version);
        if !self.complete || !self._reserved_indices()
            || !self._load_reserved(matrix, orientation, polarity) || !self._structure()
        {
            return false;
        }
        self.error_code = 3;
        if let Some(value) = format {
            self.mask = value & 7;
            self.level = (value >> 3) ^ 1;
        } else if !self._metadata(version) {
            return false;
        }
        if !self.subtypes.contains(QrSubtype::Model2) || !self._load_data(matrix, orientation, polarity) {
            return false;
        }
        let layout = qr_block_layout((version - 1) * 4 + self.level);
        let ec = layout & 31;
        let blocks = (layout >> 5) & 127;
        let shorts = (layout >> 12) & 127;
        let data = layout >> 19;
        let total = (blocks * (data + ec)) + blocks - shorts;
        self.error_code = 4;
        if !self._extract(total) || !self._deinterleave(layout) {
            return false;
        }
        self.error_code = 5;
        self._parse(version)
    }
}
