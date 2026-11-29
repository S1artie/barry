// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Read-only access to ECC200 layout, finite-field and charset assets.
//! The 30 standard square/rectangular layouts are indexed in stored order. Layout
//! fields are rows, columns, data capacity, region rows including borders, region
//! columns including borders, maximum data words per RS block, and parity per block.
//! Packed Unicode tables use 21-bit entries with an all-ones unmapped sentinel;
//! these accessors do not modify the embedded parameter/table fragments.
// One-time import of authenticated adapted Rust; recognition arithmetic preserved.
use crate::algorithm::*;

/// Return one of seven layout fields for index 0..30; return -1 for an invalid index or field.
pub fn dm_layout(index: i64, field: i64) -> i64 {
    if (index < 0_i64) || (index >= 30_i64) || (field < 0_i64) || (field >= 7_i64) {
        return -1_i64;
    }
    return asset_get_DM_LAYOUT((index * 7_i64) + field);
}

/// Find an exact rows/columns catalog match; return -1 for unsupported dimensions (no rotation inferred).
pub fn dm_size_index(rows: i64, columns: i64) -> i64 {
    let mut index: i64 = 0_i64;
    while index < 30_i64 {
        if (dm_layout(index, 0_i64) == rows) && (dm_layout(index, 1_i64) == columns) {
            return index;
        }
        index += 1_i64;
    }
    return -1_i64;
}

/// Read GF(256) exponent index 0..255; return -1 outside that half-open range.
pub fn dm_gf_exp(index: i64) -> i64 {
    return if (0_i64 <= index) && (index < 255_i64) { asset_get_DM_GF_EXP(index) } else { -1_i64 };
}

/// Read GF(256) logarithm table for byte values 0..256; return -1 outside that half-open range.
pub fn dm_gf_log(value: i64) -> i64 {
    return if (0_i64 <= value) && (value < 256_i64) { asset_get_DM_GF_LOG(value) } else { -1_i64 };
}

/// Extract a 21-bit Unicode table entry from a three-entry packed word; translate the all-ones sentinel to -1.
pub fn barry_core__dm_unpack(index: i64, pairs: bool) -> i64 {
    let packed: i64 = if pairs { asset_get_DM_PAIR_PACKED({ let __barry_left: i64 = index; let __barry_right: i64 = 3_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) } else { asset_get_DM_SINGLE_PACKED({ let __barry_left: i64 = index; let __barry_right: i64 = 3_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) };
    let value: i64 = (packed >> (({ let __barry_left: i64 = index; let __barry_right: i64 = 3_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) * 21_i64)) & 2097151_i64;
    return if value == 2097151_i64 { -1_i64 } else { value };
}

/// Map a byte under a supported single-byte ECI; return -1 for an unsupported assignment or unmapped value.
pub fn dm_single_byte(eci: i64, value: i64) -> i64 {
    let mut bank: i64 = -1_i64;
    if eci == 0_i64 {
        bank = 0_i64;
    } else if eci == 2_i64 {
        bank = 1_i64;
    } else if eci == 4_i64 {
        bank = 2_i64;
    } else if eci == 5_i64 {
        bank = 3_i64;
    } else if eci == 6_i64 {
        bank = 4_i64;
    } else if eci == 7_i64 {
        bank = 5_i64;
    } else if eci == 8_i64 {
        bank = 6_i64;
    } else if eci == 9_i64 {
        bank = 7_i64;
    } else if eci == 10_i64 {
        bank = 8_i64;
    } else if eci == 11_i64 {
        bank = 9_i64;
    } else if eci == 12_i64 {
        bank = 10_i64;
    } else if eci == 13_i64 {
        bank = 11_i64;
    } else if eci == 15_i64 {
        bank = 12_i64;
    } else if eci == 16_i64 {
        bank = 13_i64;
    } else if eci == 17_i64 {
        bank = 14_i64;
    } else if eci == 18_i64 {
        bank = 15_i64;
    } else if eci == 21_i64 {
        bank = 16_i64;
    } else if eci == 22_i64 {
        bank = 17_i64;
    } else if eci == 23_i64 {
        bank = 18_i64;
    } else if eci == 24_i64 {
        bank = 19_i64;
    }
    if (bank < 0_i64) || (value < 0_i64) || (value > 255_i64) {
        return -1_i64;
    }
    return barry_core__dm_unpack((bank * 256_i64) + value, false);
}

/// Map a supported two-byte ECI sequence to a Unicode scalar; return -1 when unsupported or unmapped.
pub fn dm_byte_pair(eci: i64, a: i64, b: i64) -> i64 {
    let mut bank: i64 = -1_i64;
    if eci == 28_i64 {
        bank = 0_i64;
    } else if eci == 30_i64 {
        bank = 1_i64;
    } else if eci == 31_i64 {
        bank = 2_i64;
    } else if eci == 32_i64 {
        bank = 3_i64;
    }
    if (bank < 0_i64) || (a < 129_i64) || (a > 254_i64) || (b < 64_i64) || (b > 254_i64) {
        return -1_i64;
    }
    return barry_core__dm_unpack((((bank * 24066_i64) + ((a - 129_i64) * 191_i64)) + b) - 64_i64, true);
}

/// Validate and map a four-byte GB18030 sequence through stored ranges; return -1 for invalid or unmapped input.
pub fn dm_gb18030_quad(a: i64, b: i64, c: i64, d: i64) -> i64 {
    if (a < 129_i64) || (a > 254_i64) || (b < 48_i64) || (b > 57_i64) || (c < 129_i64) || (c > 254_i64) || (d < 48_i64) || (d > 57_i64) {
        return -1_i64;
    }
    let pointer: i64 = (((((((((a - 129_i64) * 10_i64) + b) - 48_i64) * 126_i64) + c) - 129_i64) * 10_i64) + d) - 48_i64;
    let mut low: i64 = 0_i64;
    let mut high: i64 = 207_i64;
    while low < high {
        let middle: i64 = { let __barry_left: i64 = low + high; let __barry_right: i64 = 2_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
        let start: i64 = asset_get_DM_GB_RANGES(middle * 3_i64);
        let end: i64 = asset_get_DM_GB_RANGES((middle * 3_i64) + 1_i64);
        if pointer < start {
            high = middle;
        } else if pointer > end {
            low = middle + 1_i64;
        } else {
            return (asset_get_DM_GB_RANGES((middle * 3_i64) + 2_i64) + pointer) - start;
        }
    }
    return -1_i64;
}
