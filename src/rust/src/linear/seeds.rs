// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors.
//! Stripe proposal generation ranks local gradient energy/coherence and transition
//! evidence on two grids, suppresses overlapping centers, then emits three crop scales.
//! Centers and overlap tests use normalized image coordinates; emitted corners and
//! clipped integer bounds use source pixels. RegionSlots refer into the caller record
//! pool, while heap/features scratch is kernel-retained. Expiry clears all proposals rather
//! than exposing partially initialized regions.

// One-time import of authenticated adapted Rust; recognition arithmetic preserved.
use crate::algorithm::*;

/// Return intersection area of equal axis-aligned squares at (a,b) and (c,d); inputs share normalized coordinates and side units.
pub fn barry_core__seed_overlap(a: f64, b: f64, c: f64, d: f64, side: f64) -> f64 {
    return maximum(0.0_f64, minimum(a + side, c + side) - maximum(a, c)) * maximum(0.0_f64, minimum(b + side, d + side) - maximum(b, d));
}

/// Reusable StripeSeedKernel state. Scratch belongs to this owner and is overwritten between calls;
/// result fields must be consumed only after the corresponding recognition/refinement succeeds.
#[derive(Debug)]
pub struct StripeSeedKernel {
    /// Up to 1024 cell energy/coherence ranking scores.
    pub scores: crate::buffers::F64Buffer,
    /// Reusable cell-index max heap, later reused for accepted-center indices.
    pub priority: crate::buffers::I64Buffer,
    /// Batched gradient tensor components (xx, xy, yy).
    pub features: crate::buffers::F64Buffer,
    /// Two transition counts per batched cell, one for each sampling direction.
    pub changes: crate::buffers::I64Buffer,
    /// Up to 16 normalized x/y center pairs from both grid modes.
    pub centers: crate::buffers::F64Buffer,
    /// 48 record-pool-backed region slots; the caller pool must accompany every access.
    pub regions: RegionSlots,
    /// Number of emitted region proposals, 0..=48.
    pub count: i64,
    /// Zero for normal completion; 1 for deadline expiry with cleared proposals.
    pub stop_code: i64,
}

impl StripeSeedKernel {
    /// Construct the owner and allocate its bounded reusable scratch; no input is retained.
    pub fn new(records: &mut RecordPool) -> Self {
        let mut __field_scores: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_priority: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_features: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_changes: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_centers: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let __field_regions: RegionSlots;
        let mut __field_count = 0;
        let mut __field_stop_code = 0;
        '__ctor_31: {
            __field_scores = crate::buffers::filled_f64(0.0_f64, usize::try_from(1024_i64).expect("negative capacity"));
            __field_priority = crate::buffers::filled_i64(0_i64, usize::try_from(1024_i64).expect("negative capacity"));
            __field_features = crate::buffers::filled_f64(0.0_f64, usize::try_from(48_i64).expect("negative capacity"));
            __field_changes = crate::buffers::filled_i64(0_i64, usize::try_from(32_i64).expect("negative capacity"));
            __field_centers = crate::buffers::filled_f64(0.0_f64, usize::try_from(32_i64).expect("negative capacity"));
            __field_regions = barry_core__cnn_region_slots(records, 48_i64);
            __field_count = 0_i64;
            __field_stop_code = 0_i64;
            for i in 0_i64..48_i64 {
                let region: &RefCell<CNNRegion> = __field_regions.get(records, i);
                { let __barry_value = 0_i64; region.borrow_mut().support = __barry_value; };
            }
        }
        StripeSeedKernel {
            scores: __field_scores,
            priority: __field_priority,
            features: __field_features,
            changes: __field_changes,
            centers: __field_centers,
            regions: __field_regions,
            count: __field_count,
            stop_code: __field_stop_code,
        }
    }

    /// Clear all 48 record-pool proposals and their matrix metadata; slot ownership remains with the supplied pool.
    pub fn _clear_regions(&self, records: &RecordPool) {
        for i in 0_i64..48_i64 {
            let region: &RefCell<CNNRegion> = self.regions.get(records, i);
            for j in 0_i64..8_i64 {
                { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(j); region.borrow_mut().corners[__barry_index] = __barry_value; };
            }
            { let __barry_value = 0_i64; region.borrow_mut().left = __barry_value; };
            { let __barry_value = 0_i64; region.borrow_mut().top = __barry_value; };
            { let __barry_value = 0_i64; region.borrow_mut().right = __barry_value; };
            { let __barry_value = 0_i64; region.borrow_mut().bottom = __barry_value; };
            { let __barry_value = 0.0_f64; region.borrow_mut().angle = __barry_value; };
            { let __barry_value = 0_i64; region.borrow_mut().support = __barry_value; };
            { let __barry_value = 0.0_f64; region.borrow_mut().score = __barry_value; };
            { let __barry_value = 0_i64; region.borrow_mut().specialist = __barry_value; };
            { let __barry_value = 0.0_f64; region.borrow_mut().quality = __barry_value; };
            barry_core__cnn_clear_matrix(region);
        }
    }

    /// Mark deadline stop code 1, clear all proposals, and return zero; no partial proposal population escapes.
    pub fn _expired(&mut self, records: &RecordPool) -> i64 {
        { let __barry_value = 0_i64; self.count = __barry_value; };
        { let __barry_value = 1_i64; self.stop_code = __barry_value; };
        self._clear_regions(records);
        return 0_i64;
    }

    /// Restore the descending score heap in-place; equal scores prefer the smaller cell index for deterministic selection.
    pub fn _sift(&mut self, root: i64, count: i64) {
        let mut parent: i64 = root;
        let value: i64 = to_i64(&(to_i64(&(self.priority[crate::numeric::checked_scratch_index(parent)]))));
        let score: f64 = to_f64(&(to_f64(&(self.scores[crate::numeric::checked_scratch_index(value)]))));
        while ((parent * 2_i64) + 1_i64) < count {
            let mut child: i64 = (parent * 2_i64) + 1_i64;
            let mut index: i64 = to_i64(&(to_i64(&(self.priority[crate::numeric::checked_scratch_index(child)]))));
            let mut child_score: f64 = to_f64(&(to_f64(&(self.scores[crate::numeric::checked_scratch_index(index)]))));
            if (child + 1_i64) < count {
                let right: i64 = to_i64(&(to_i64(&(self.priority[crate::numeric::checked_scratch_index(child + 1_i64)]))));
                let right_score: f64 = to_f64(&(to_f64(&(self.scores[crate::numeric::checked_scratch_index(right)]))));
                if (right_score > child_score) || ((right_score == child_score) && (right < index)) {
                    child += 1_i64;
                    index = right;
                    child_score = right_score;
                }
            }
            if (score > child_score) || ((score == child_score) && (value < index)) {
                break;
            }
            { let __barry_value = to_i64(&(index)); let __barry_index = crate::numeric::checked_scratch_index(parent); self.priority[__barry_index] = __barry_value; };
            parent = child;
        }
        { let __barry_value = to_i64(&(value)); let __barry_index = crate::numeric::checked_scratch_index(parent); self.priority[__barry_index] = __barry_value; };
    }

    /// Rank source gradients/transitions in bounded batches, suppress overlapping normalized centers, and emit up to 48 source-pixel crops.
    /// Width/height are pixels, stride is bytes; deadline is absolute perf_counter time. Expiry returns zero with stop_code 1 and cleared records.
    pub(crate) fn find_contexts(&mut self, records: &RecordPool, numerics: &mut DecodeNumerics, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64) -> i64 { { let __barry_value = 0_i64; self.count = __barry_value; };
    { let __barry_value = 0_i64; self.stop_code = __barry_value; };
    self._clear_regions(records);
    if perf_counter() >= deadline {
        return self._expired(records);
    }
    if (width < 3_i64) || (height < 3_i64) {
        return 0_i64;
    }
    let nx: i64 = minimum(8_i64, width - 2_i64);
    let ny: i64 = minimum(8_i64, height - 2_i64);
    let cols: i64 = minimum(32_i64, { let __barry_left: i64 = width - 2_i64; let __barry_right: i64 = nx; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } });
    let rows: i64 = minimum(32_i64, { let __barry_left: i64 = height - 2_i64; let __barry_right: i64 = ny; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } });
    let mut selected: i64 = 0_i64;
    let mut a: f64;
    let mut b: f64;
    let mut c_left: f64;
    let mut c_top: f64;
    let mut duplicate: bool;
    let _old: i64;
    // Two gradient-grid modes contribute centers, not decoder votes. Ranking is
    // deterministic and overlap suppression operates in normalized coordinates.
    for mode in 0_i64..2_i64 {
        let before: i64 = selected;
        let cells: i64 = rows * cols;
        let mut index: i64;
        for first in (0_i64..cells).step_by(16) {
            let batch: i64 = minimum(16_i64, cells - first);
            if !{ let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_4 = mode != 0_i64; let __barry_arg_5 = first; let __barry_arg_6 = batch; let __barry_arg_7 = cols; let __barry_arg_8 = rows; let __barry_arg_9 = nx; let __barry_arg_10 = ny; let __barry_arg_13 = deadline; numerics.seed_features(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, &mut self.features, &mut self.changes, __barry_arg_13) } {
                return self._expired(records);
            }
            for local in 0_i64..batch {
                let xx: f64 = to_f64(&(to_f64(&(self.features[crate::numeric::checked_scratch_index(local * 3_i64)]))));
                let xy: f64 = to_f64(&(to_f64(&(self.features[crate::numeric::checked_scratch_index((local * 3_i64) + 1_i64)]))));
                let yy: f64 = to_f64(&(to_f64(&(self.features[crate::numeric::checked_scratch_index((local * 3_i64) + 2_i64)]))));
                let mut transitions: i64 = to_i64(&(to_i64(&(self.changes[crate::numeric::checked_scratch_index(local * 2_i64)]))));
                if xx < yy {
                    transitions = to_i64(&(to_i64(&(self.changes[crate::numeric::checked_scratch_index((local * 2_i64) + 1_i64)]))));
                }
                let energy: f64 = xx + yy;
                let delta: f64 = xx - yy;
                let cross: f64 = xy;
                let coherence: f64 = (((delta * delta) + ((4.0_f64 * cross) * cross)) as f64) / (maximum(energy * energy, 1.0_f64) as f64);
                index = first + local;
                { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(index); self.scores[__barry_index] = __barry_value; };
                if (energy >= 1000.0_f64) && (coherence >= 0.25_f64) && (transitions >= 3_i64) {
                    { let __barry_value = (energy * coherence) * coherence; let __barry_index = crate::numeric::checked_scratch_index(index); self.scores[__barry_index] = __barry_value; };
                }
                { let __barry_value = to_i64(&(index)); let __barry_index = crate::numeric::checked_scratch_index(index); self.priority[__barry_index] = __barry_value; };
            }
        }
        let mut root: i64 = ({ let __barry_left: i64 = cells; let __barry_right: i64 = 2_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) - 1_i64;
        while root > (-1_i64) {
            self._sift(to_i64(&(root)), cells);
            root -= 1 as i64;
        }
        let mut remaining: i64 = cells;
        while remaining > 0_i64 {
            if perf_counter() >= deadline {
                return self._expired(records);
            }
            index = to_i64(&(to_i64(&(self.priority[crate::numeric::checked_scratch_index(0_i64)]))));
            if to_f64(&(to_f64(&(self.scores[crate::numeric::checked_scratch_index(index)])))) <= 0.0_f64 {
                break;
            }
            remaining -= 1_i64;
            if remaining > 0_i64 {
                { let __barry_value = to_i64(&(to_i64(&(self.priority[crate::numeric::checked_scratch_index(remaining)])))); let __barry_index = crate::numeric::checked_scratch_index(0_i64); self.priority[__barry_index] = __barry_value; };
                self._sift(0_i64, remaining);
            }
            let row: i64 = { let __barry_left: i64 = index; let __barry_right: i64 = cols; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
            let col: i64 = { let __barry_left: i64 = index; let __barry_right: i64 = cols; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            let r0: i64 = maximum(0_i64, row - 4_i64);
            let r1: i64 = minimum(rows, row + 5_i64);
            let c0: i64 = maximum(0_i64, col - 4_i64);
            let c1: i64 = minimum(cols, col + 5_i64);
            let mut total: f64 = 0.0_f64;
            let mut weighted_y: f64 = 0.0_f64;
            let _c: i64;
            let _r: i64;
            for r in r0..r1 {
                let mut row_sum: f64 = 0.0_f64;
                for c in c0..c1 {
                    row_sum += to_f64(&(to_f64(&(self.scores[crate::numeric::checked_scratch_index((r * cols) + c)]))));
                }
                total += row_sum;
                weighted_y += row_sum * (to_f64(&(r)) + 0.5_f64);
            }
            let mut weighted_x: f64 = 0.0_f64;
            for c in c0..c1 {
                let mut column_sum: f64 = 0.0_f64;
                for r in r0..r1 {
                    column_sum += to_f64(&(to_f64(&(self.scores[crate::numeric::checked_scratch_index((r * cols) + c)]))));
                }
                weighted_x += column_sum * (to_f64(&(c)) + 0.5_f64);
            }
            let cy: f64 = (((weighted_y as f64) / (total as f64)) as f64) / (to_f64(&(rows)) as f64);
            let cx: f64 = (((weighted_x as f64) / (total as f64)) as f64) / (to_f64(&(cols)) as f64);
            a = maximum(0.0_f64, minimum((2.0_f64 as f64) / (3.0_f64 as f64), cx - ((1.0_f64 as f64) / (6.0_f64 as f64))));
            b = maximum(0.0_f64, minimum((2.0_f64 as f64) / (3.0_f64 as f64), cy - ((1.0_f64 as f64) / (6.0_f64 as f64))));
            duplicate = false;
            for old in 0_i64..selected {
                c_left = maximum(0.0_f64, minimum((2.0_f64 as f64) / (3.0_f64 as f64), to_f64(&(to_f64(&(self.centers[crate::numeric::checked_scratch_index(2_i64 * old)])))) - ((1.0_f64 as f64) / (6.0_f64 as f64))));
                c_top = maximum(0.0_f64, minimum((2.0_f64 as f64) / (3.0_f64 as f64), to_f64(&(to_f64(&(self.centers[crate::numeric::checked_scratch_index((2_i64 * old) + 1_i64)])))) - ((1.0_f64 as f64) / (6.0_f64 as f64))));
                if (barry_core__seed_overlap(a, b, c_left, c_top, (1.0_f64 as f64) / (3.0_f64 as f64))) >= ((0.5_f64 as f64) / (9.0_f64 as f64)) {
                    duplicate = true;
                    break;
                }
            }
            if duplicate {
                continue;
            }
            { let __barry_value = cx; let __barry_index = crate::numeric::checked_scratch_index(2_i64 * selected); self.centers[__barry_index] = __barry_value; };
            { let __barry_value = cy; let __barry_index = crate::numeric::checked_scratch_index((2_i64 * selected) + 1_i64); self.centers[__barry_index] = __barry_value; };
            selected += 1_i64;
            if (selected - before) == 8_i64 {
                break;
            }
        }
    }
    let mut found: i64 = 0_i64;
    // Expand retained centers at three crop scales. Clamping can make distinct
    // centers yield the same crop, so suppress identical windows per scale.
    for scale in 0_i64..3_i64 {
        let mut side: f64 = (1.0_f64 as f64) / (6.0_f64 as f64);
        if scale == 1_i64 {
            side = (1.0_f64 as f64) / (3.0_f64 as f64);
        } else if scale == 2_i64 {
            side = (2.0_f64 as f64) / (3.0_f64 as f64);
        }
        let mut kept: i64 = 0_i64;
        for center in 0_i64..selected {
            if perf_counter() >= deadline {
                return self._expired(records);
            }
            a = maximum(0.0_f64, minimum(1.0_f64 - side, to_f64(&(to_f64(&(self.centers[crate::numeric::checked_scratch_index(2_i64 * center)])))) - (0.5_f64 * side)));
            b = maximum(0.0_f64, minimum(1.0_f64 - side, to_f64(&(to_f64(&(self.centers[crate::numeric::checked_scratch_index((2_i64 * center) + 1_i64)])))) - (0.5_f64 * side)));
            duplicate = false;
            for old in 0_i64..kept {
                let accepted: i64 = to_i64(&(to_i64(&(self.priority[crate::numeric::checked_scratch_index(old)]))));
                c_left = maximum(0.0_f64, minimum(1.0_f64 - side, to_f64(&(to_f64(&(self.centers[crate::numeric::checked_scratch_index(2_i64 * accepted)])))) - (0.5_f64 * side)));
                c_top = maximum(0.0_f64, minimum(1.0_f64 - side, to_f64(&(to_f64(&(self.centers[crate::numeric::checked_scratch_index((2_i64 * accepted) + 1_i64)])))) - (0.5_f64 * side)));
                if (a == c_left) && (b == c_top) {
                    duplicate = true;
                    break;
                }
            }
            if duplicate {
                continue;
            }
            { let __barry_value = to_i64(&(center)); let __barry_index = crate::numeric::checked_scratch_index(kept); self.priority[__barry_index] = __barry_value; };
            kept += 1_i64;
            let region: &RefCell<CNNRegion> = self.regions.get(records, found);
            let left: f64 = a * to_f64(&(width));
            let top: f64 = b * to_f64(&(height));
            let right: f64 = (a + side) * to_f64(&(width));
            let bottom: f64 = (b + side) * to_f64(&(height));
            { let __barry_value = left; let __barry_index = crate::numeric::checked_scratch_index(0_i64); region.borrow_mut().corners[__barry_index] = __barry_value; };
            { let __barry_value = top; let __barry_index = crate::numeric::checked_scratch_index(1_i64); region.borrow_mut().corners[__barry_index] = __barry_value; };
            { let __barry_value = right; let __barry_index = crate::numeric::checked_scratch_index(2_i64); region.borrow_mut().corners[__barry_index] = __barry_value; };
            { let __barry_value = top; let __barry_index = crate::numeric::checked_scratch_index(3_i64); region.borrow_mut().corners[__barry_index] = __barry_value; };
            { let __barry_value = right; let __barry_index = crate::numeric::checked_scratch_index(4_i64); region.borrow_mut().corners[__barry_index] = __barry_value; };
            { let __barry_value = bottom; let __barry_index = crate::numeric::checked_scratch_index(5_i64); region.borrow_mut().corners[__barry_index] = __barry_value; };
            { let __barry_value = left; let __barry_index = crate::numeric::checked_scratch_index(6_i64); region.borrow_mut().corners[__barry_index] = __barry_value; };
            { let __barry_value = bottom; let __barry_index = crate::numeric::checked_scratch_index(7_i64); region.borrow_mut().corners[__barry_index] = __barry_value; };
            { let __barry_value = maximum(0_i64, minimum(width, to_i64(&(floor(left))))); region.borrow_mut().left = __barry_value; };
            { let __barry_value = maximum(0_i64, minimum(height, to_i64(&(floor(top))))); region.borrow_mut().top = __barry_value; };
            { let __barry_value = maximum(0_i64, minimum(width, to_i64(&(ceil(right))))); region.borrow_mut().right = __barry_value; };
            { let __barry_value = maximum(0_i64, minimum(height, to_i64(&(ceil(bottom))))); region.borrow_mut().bottom = __barry_value; };
            found += 1_i64;
        }
    }
    if perf_counter() >= deadline {
        return self._expired(records);
    }
    { let __barry_value = found; self.count = __barry_value; };
    return found; }
}
