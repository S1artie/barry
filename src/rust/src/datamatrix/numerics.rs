// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Bounded numerical kernels for ECC200 source grouping and border evidence.
//! Callers provide reusable output/scratch slices; asserted extents protect fixed
//! capacities. Image samples use gray levels, geometric tracks use pixel distances,
//! and catalog border plans use the frontend normalized 0..144 symbol frame.
//! Deadlines are absolute perf_counter times, not fresh per-kernel durations.
//! Negative counts and false results may leave scratch partially written; consumers
//! must honor the returned count/status rather than inspect an unfinished suffix.
// One-time import of authenticated adapted Rust; recognition arithmetic preserved.
use crate::algorithm::*;


/// ECC200 numerical service with an explicit permanent close guard; buffers are supplied by the caller.
#[derive(Debug)]
pub struct DmNumerics {
    /// Permanent closed state; subsequent processing is invalid.
    pub closed: bool,
}

impl DmNumerics {
    /// Construct an open numerical backend; callers provide all numerical buffers.
    pub fn new() -> Self {
        let mut __field_closed = false;
        '__ctor_17: {
            __field_closed = false;
        }
        DmNumerics {
            closed: __field_closed,
        }
    }

    /// Select bounded transitions between known module bits for refinement; unknown cells provide no edge proof.
    pub fn grid_edges(&self, matrix: &[i64], rows: i64, columns: i64, edges: &mut [i64], deadline: f64) -> i64 {
assert!(!self.closed, "Data Matrix numerical backend is closed");
assert!(rows >= 1 && rows <= 144 && columns >= 1 && columns <= 144, "invalid Data Matrix numerical extent");
assert!(matrix.len() >= (rows * columns) as usize && edges.len() >= (128) as usize, "short Data Matrix numerical buffers");

        if self.closed {
            panic!("{}", "Data Matrix numerical backend is closed".to_string());
        }
        if dm_size_index(rows, columns) < 0_i64 {
            panic!("{}", "invalid Data Matrix grid layout".to_string());
        }
        if deadline != deadline {
            panic!("{}", "invalid Data Matrix deadline".to_string());
        }
        if perf_counter() >= deadline {
            return -1_i64;
        }
        let mut vertical: i64 = 0_i64;
        let mut horizontal: i64 = 0_i64;
        let _axis: i64 = 0_i64;
        let _row: i64 = 0_i64;
        let _column: i64 = 0_i64;
        let mut a: i64;
        let mut b: i64;
        let mut index: i64;
        for axis in 0_i64..2_i64 {
            for row in 0_i64..(if axis == 0_i64 { rows } else { rows - 1_i64 }) {
                if perf_counter() >= deadline {
                    return -1_i64;
                }
                for column in 0_i64..(if axis == 0_i64 { columns - 1_i64 } else { columns }) {
                    index = (row * columns) + column;
                    a = matrix[crate::numeric::checked_scratch_index(index)];
                    b = matrix[crate::numeric::checked_scratch_index(index + (if axis == 0_i64 { 1_i64 } else { columns }))];
                    if ((a == 0_i64) && (b == 1_i64)) || ((a == 1_i64) && (b == 0_i64)) {
                        if axis == 0_i64 {
                            vertical += 1_i64;
                        } else {
                            horizontal += 1_i64;
                        }
                    }
                }
            }
        }
        if (vertical < 12_i64) || (horizontal < 12_i64) {
            return if perf_counter() >= deadline { -1_i64 } else { 0_i64 };
        }
        let mut used: i64 = 0_i64;
        for axis in 0_i64..2_i64 {
            let count: i64 = if axis == 0_i64 { vertical } else { horizontal };
            let k: i64 = minimum(64_i64, count);
            let mut rank: i64 = 0_i64;
            let mut selected: i64 = 0_i64;
            for row in 0_i64..(if axis == 0_i64 { rows } else { rows - 1_i64 }) {
                if perf_counter() >= deadline {
                    return -1_i64;
                }
                for column in 0_i64..(if axis == 0_i64 { columns - 1_i64 } else { columns }) {
                    index = (row * columns) + column;
                    a = matrix[crate::numeric::checked_scratch_index(index)];
                    b = matrix[crate::numeric::checked_scratch_index(index + (if axis == 0_i64 { 1_i64 } else { columns }))];
                    if ((a == 0_i64) && (b == 1_i64)) || ((a == 1_i64) && (b == 0_i64)) {
                        if (selected < k) && (rank == ({ let __barry_left: i64 = selected * (count - 1_i64); let __barry_right: i64 = k - 1_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } })) {
                            { let __barry_value = (axis * 20736_i64) + index; let __barry_index = crate::numeric::checked_scratch_index(used); edges[__barry_index] = __barry_value; };
                            used += 1_i64;
                            selected += 1_i64;
                        }
                        rank += 1_i64;
                    }
                }
            }
        }
        return if perf_counter() < deadline { used } else { -1_i64 };
    }

    /// Fit edge offsets against along-track positions with tolerance-based support selection; output is caller-provided fit scratch.
    pub fn fit_support(&self, offsets: &[f64], alongs: &[f64], count: i64, length: f64, tolerance: f64, out: &mut [f64], deadline: f64) -> i64 {
assert!(!self.closed, "Data Matrix numerical backend is closed");
assert!(count >= 0 && count <= 24, "invalid Data Matrix numerical extent");
assert!(offsets.len() >= (count) as usize && alongs.len() >= (count) as usize && out.len() >= (2) as usize, "short Data Matrix numerical buffers");

        if self.closed {
            panic!("{}", "Data Matrix numerical backend is closed".to_string());
        }
        if (count < 0_i64) || (count > 24_i64) {
            panic!("{}", "invalid Data Matrix support count".to_string());
        }
        { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(0_i64); out[__barry_index] = __barry_value; };
        { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(1_i64); out[__barry_index] = __barry_value; };
        if (!f64_isfinite(length)) || (length <= 0.0_f64) || (!f64_isfinite(tolerance)) || (tolerance <= 0.0_f64) {
            panic!("{}", "invalid Data Matrix support dimensions".to_string());
        }
        if deadline != deadline {
            panic!("{}", "invalid Data Matrix support deadline".to_string());
        }
        if perf_counter() >= deadline {
            return -1_i64;
        }
        let _i: i64 = 0_i64;
        let mut a: i64 = 0_i64;
        let mut b: i64 = 0_i64;
        let _k: i64 = 0_i64;
        let mut ordinary: bool = ((1e-50_f64 <= length) && (length <= 1e+50_f64)) && (tolerance <= 1e+50_f64);
        let mut minimum_along: f64 = 0.0_f64;
        let mut maximum_along: f64 = 0.0_f64;
        let mut minimum_index: i64 = 0_i64;
        let mut maximum_index: i64 = 0_i64;
        let mut along: f64;
        for i in 0_i64..count {
            let offset: f64 = to_f64(&(offsets[crate::numeric::checked_scratch_index(i)]));
            along = to_f64(&(alongs[crate::numeric::checked_scratch_index(i)]));
            if (!f64_isfinite(offset)) || (!f64_isfinite(along)) {
                return if perf_counter() >= deadline { -1_i64 } else { 0_i64 };
            }
            ordinary = ordinary && ((offset).abs() <= 1e+50_f64) && ((along).abs() <= 1e+50_f64);
            if (i == 0_i64) || (along < minimum_along) {
                minimum_along = along;
                minimum_index = i;
            }
            if (i == 0_i64) || (along > maximum_along) {
                maximum_along = along;
                maximum_index = i;
            }
        }
        if count < 5_i64 {
            return if perf_counter() >= deadline { -1_i64 } else { 0_i64 };
        }
        let mut best_loss: f64 = 0.0_f64;
        let mut best_slope: f64 = 0.0_f64;
        let mut best_intercept: f64 = 0.0_f64;
        let mut found: bool = false;
        if ordinary {
            a = minimum(minimum_index, maximum_index);
            b = maximum(minimum_index, maximum_index);
            let witness_baseline: f64 = to_f64(&(alongs[crate::numeric::checked_scratch_index(b)])) - to_f64(&(alongs[crate::numeric::checked_scratch_index(a)]));
            if (witness_baseline).abs() >= (0.35_f64 * length) {
                best_slope = ((to_f64(&(offsets[crate::numeric::checked_scratch_index(b)])) - to_f64(&(offsets[crate::numeric::checked_scratch_index(a)]))) as f64) / (witness_baseline as f64);
                best_intercept = to_f64(&(offsets[crate::numeric::checked_scratch_index(a)])) - (best_slope * (to_f64(&(alongs[crate::numeric::checked_scratch_index(a)])) - (length * 0.5_f64)));
                found = true;
                for i in 0_i64..count {
                    if (({ let __barry_left: i64 = i; let __barry_right: i64 = 8_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                        return -1_i64;
                    }
                    let witness_residual: f64 = (to_f64(&(offsets[crate::numeric::checked_scratch_index(i)])) - best_intercept) - (best_slope * (to_f64(&(alongs[crate::numeric::checked_scratch_index(i)])) - (length * 0.5_f64)));
                    if (witness_residual).abs() > tolerance {
                        found = false;
                        break;
                    }
                }
            }
        }
        let mut difference: f64;
        let mut intercept: f64;
        let mut product: f64;
        let mut residual: f64;
        let mut slope: f64;
        for a in 0_i64..(if found { 0_i64 } else { count }) {
            if perf_counter() >= deadline {
                return -1_i64;
            }
            for b in (a + 1_i64)..count {
                let baseline: f64 = to_f64(&(alongs[crate::numeric::checked_scratch_index(b)])) - to_f64(&(alongs[crate::numeric::checked_scratch_index(a)]));
                if !f64_isfinite(baseline) {
                    return if perf_counter() >= deadline { -1_i64 } else { 0_i64 };
                }
                if (baseline).abs() < (0.35_f64 * length) {
                    continue;
                }
                difference = to_f64(&(offsets[crate::numeric::checked_scratch_index(b)])) - to_f64(&(offsets[crate::numeric::checked_scratch_index(a)]));
                if (!f64_isfinite(difference)) || (baseline == 0.0_f64) {
                    return if perf_counter() >= deadline { -1_i64 } else { 0_i64 };
                }
                slope = (difference as f64) / (baseline as f64);
                let mut centered: f64 = to_f64(&(alongs[crate::numeric::checked_scratch_index(a)])) - (length * 0.5_f64);
                product = slope * centered;
                intercept = to_f64(&(offsets[crate::numeric::checked_scratch_index(a)])) - product;
                if (!f64_isfinite(slope)) || (!f64_isfinite(centered)) || (!f64_isfinite(product)) || (!f64_isfinite(intercept)) {
                    return if perf_counter() >= deadline { -1_i64 } else { 0_i64 };
                }
                let mut inliers: i64 = 0_i64;
                let mut first: f64 = length;
                let mut last: f64 = 0.0_f64;
                let mut loss: f64 = 0.0_f64;
                for k in 0_i64..count {
                    along = to_f64(&(alongs[crate::numeric::checked_scratch_index(k)]));
                    centered = along - (length * 0.5_f64);
                    product = slope * centered;
                    difference = to_f64(&(offsets[crate::numeric::checked_scratch_index(k)])) - intercept;
                    residual = difference - product;
                    if (!f64_isfinite(centered)) || (!f64_isfinite(product)) || (!f64_isfinite(difference)) || (!f64_isfinite(residual)) {
                        return if perf_counter() >= deadline { -1_i64 } else { 0_i64 };
                    }
                    if residual > tolerance {
                        loss += 4.0_f64 * (residual - tolerance);
                    } else if residual < (-tolerance) {
                        loss += (-residual) - tolerance;
                    }
                    if !f64_isfinite(loss) {
                        return if perf_counter() >= deadline { -1_i64 } else { 0_i64 };
                    }
                    if (residual).abs() <= tolerance {
                        inliers += 1_i64;
                        first = minimum(first, along);
                        last = maximum(last, along);
                    }
                }
                let span: f64 = last - first;
                if !f64_isfinite(span) {
                    return if perf_counter() >= deadline { -1_i64 } else { 0_i64 };
                }
                if (inliers < 5_i64) || (span < (0.35_f64 * length)) {
                    continue;
                }
                if (!found) || (loss < best_loss) || ((loss == best_loss) && (intercept > best_intercept)) {
                    found = true;
                    best_loss = loss;
                    best_slope = slope;
                    best_intercept = intercept;
                }
            }
        }
        if !found {
            return if perf_counter() >= deadline { -1_i64 } else { 0_i64 };
        }
        let mut total: f64 = 0.0_f64;
        let mut st: f64 = 0.0_f64;
        let mut sd: f64 = 0.0_f64;
        let mut stt: f64 = 0.0_f64;
        let mut std: f64 = 0.0_f64;
        for i in 0_i64..count {
            let distance: f64 = to_f64(&(offsets[crate::numeric::checked_scratch_index(i)]));
            along = to_f64(&(alongs[crate::numeric::checked_scratch_index(i)])) - (length * 0.5_f64);
            product = best_slope * along;
            difference = distance - best_intercept;
            residual = difference - product;
            if (!f64_isfinite(along)) || (!f64_isfinite(product)) || (!f64_isfinite(difference)) || (!f64_isfinite(residual)) {
                return if perf_counter() >= deadline { -1_i64 } else { 0_i64 };
            }
            if (residual).abs() <= tolerance {
                total += 1.0_f64;
                st += along;
                sd += distance;
                stt += along * along;
                std += along * distance;
                if (!f64_isfinite(st)) || (!f64_isfinite(sd)) || (!f64_isfinite(stt)) || (!f64_isfinite(std)) {
                    return if perf_counter() >= deadline { -1_i64 } else { 0_i64 };
                }
            }
        }
        if total < 5.0_f64 {
            return if perf_counter() >= deadline { -1_i64 } else { 0_i64 };
        }
        let mut left: f64 = total * stt;
        let mut right: f64 = st * st;
        let determinant: f64 = left - right;
        if (!f64_isfinite(left)) || (!f64_isfinite(right)) || (!f64_isfinite(determinant)) {
            return if perf_counter() >= deadline { -1_i64 } else { 0_i64 };
        }
        slope = 0.0_f64;
        if determinant > 1e-09_f64 {
            left = total * std;
            right = st * sd;
            difference = left - right;
            if (!f64_isfinite(left)) || (!f64_isfinite(right)) || (!f64_isfinite(difference)) {
                return if perf_counter() >= deadline { -1_i64 } else { 0_i64 };
            }
            slope = (difference as f64) / (determinant as f64);
        }
        product = slope * st;
        difference = sd - product;
        intercept = (difference as f64) / (total as f64);
        if (!f64_isfinite(slope)) || (!f64_isfinite(product)) || (!f64_isfinite(difference)) || (!f64_isfinite(intercept)) {
            return if perf_counter() >= deadline { -1_i64 } else { 0_i64 };
        }
        if perf_counter() >= deadline {
            return -1_i64;
        }
        { let __barry_value = slope; let __barry_index = crate::numeric::checked_scratch_index(0_i64); out[__barry_index] = __barry_value; };
        { let __barry_value = intercept; let __barry_index = crate::numeric::checked_scratch_index(1_i64); out[__barry_index] = __barry_value; };
        return 1_i64;
    }

    /// Copy 1..640 sampled gray values into a bounded source-frame row; reject expiry before completing the copy.
    pub fn store_row(&self, values: &[f64], count: i64, frame: &mut [f64], offset: i64, deadline: f64) -> bool {
assert!(!self.closed, "Data Matrix numerical backend is closed");
assert!(count >= 1 && count <= 640 && offset >= 0 && offset <= 409600 && count <= 409600 - offset, "invalid Data Matrix numerical extent");
assert!(values.len() >= (count) as usize && frame.len() >= (offset + count) as usize, "short Data Matrix numerical buffers");

        if self.closed {
            panic!("{}", "Data Matrix numerical backend is closed".to_string());
        }
        if (count < 1_i64) || (count > 640_i64) || (offset < 0_i64) || ((offset + count) > 409600_i64) {
            panic!("{}", "invalid Data Matrix source row".to_string());
        }
        if perf_counter() >= deadline {
            return false;
        }
        for i in 0_i64..count {
            { let __barry_value = to_f64(&(values[crate::numeric::checked_scratch_index(i)])); let __barry_index = crate::numeric::checked_scratch_index(offset + i); frame[__barry_index] = __barry_value; };
        }
        return perf_counter() < deadline;
    }

    /// Compute source-frame minimum/maximum gray levels into two output slots for threshold initialization.
    pub fn extrema(&self, frame: &[f64], count: i64, levels: &mut [f64], deadline: f64) -> bool {
assert!(!self.closed, "Data Matrix numerical backend is closed");
assert!(count >= 1 && count <= 409600, "invalid Data Matrix numerical extent");
assert!(frame.len() >= (count) as usize && levels.len() >= (2) as usize, "short Data Matrix numerical buffers");

        if self.closed {
            panic!("{}", "Data Matrix numerical backend is closed".to_string());
        }
        if (count < 1_i64) || (count > 409600_i64) {
            panic!("{}", "invalid Data Matrix source levels".to_string());
        }
        let mut low: f64 = 255.0_f64;
        let mut high: f64 = 0.0_f64;
        for i in 0_i64..count {
            if (({ let __barry_left: i64 = i; let __barry_right: i64 = 1024_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return false;
            }
            let value: f64 = to_f64(&(frame[crate::numeric::checked_scratch_index(i)]));
            low = minimum(low, value);
            high = maximum(high, value);
        }
        { let __barry_value = low; let __barry_index = crate::numeric::checked_scratch_index(0_i64); levels[__barry_index] = __barry_value; };
        { let __barry_value = high; let __barry_index = crate::numeric::checked_scratch_index(1_i64); levels[__barry_index] = __barry_value; };
        return perf_counter() < deadline;
    }

    /// Build a 256-bin source histogram and derive global/dark/light threshold alternatives around the baseline.
    pub fn source_thresholds(&self, frame: &[f64], count: i64, baseline: f64, histogram: &mut [i64], out: &mut [f64], deadline: f64) -> i64 {
assert!(!self.closed, "Data Matrix numerical backend is closed");
assert!(count >= 1 && count <= 409600, "invalid Data Matrix numerical extent");
assert!(frame.len() >= (count) as usize && histogram.len() >= (256) as usize && out.len() >= (3) as usize, "short Data Matrix numerical buffers");

        if self.closed {
            panic!("{}", "Data Matrix numerical backend is closed".to_string());
        }
        if (count < 1_i64) || (count > 409600_i64) || (!f64_isfinite(baseline)) || (baseline < 0.0_f64) || (baseline > 255.0_f64) {
            panic!("{}", "invalid Data Matrix source thresholds".to_string());
        }
        if deadline != deadline {
            panic!("{}", "invalid Data Matrix source deadline".to_string());
        }
        if perf_counter() >= deadline {
            return -1_i64;
        }
        let _i: i64 = 0_i64;
        for i in 0_i64..256_i64 {
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i); histogram[__barry_index] = __barry_value; };
        }
        let mut low: f64 = to_f64(&(frame[crate::numeric::checked_scratch_index(0_i64)]));
        let mut high: f64 = low;
        let mut frequency: i64;
        for i in 0_i64..count {
            if (({ let __barry_left: i64 = i; let __barry_right: i64 = 1024_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return -1_i64;
            }
            let value: f64 = to_f64(&(frame[crate::numeric::checked_scratch_index(i)]));
            if !f64_isfinite(value) {
                return if perf_counter() >= deadline { -1_i64 } else { 0_i64 };
            }
            low = minimum(low, value);
            high = maximum(high, value);
            let bin_index: i64 = to_i64(&(minimum(255.0_f64, maximum(0.0_f64, value + 0.5_f64))));
            frequency = to_i64(&(histogram[crate::numeric::checked_scratch_index(bin_index)]));
            { let __barry_value = frequency + 1_i64; let __barry_index = crate::numeric::checked_scratch_index(bin_index); histogram[__barry_index] = __barry_value; };
        }
        if (high - low) < 24.0_f64 {
            return if perf_counter() >= deadline { -1_i64 } else { 0_i64 };
        }
        let mut mode: i64 = 0_i64;
        let mut maximum: i64 = 0_i64;
        for i in 0_i64..256_i64 {
            frequency = to_i64(&(histogram[crate::numeric::checked_scratch_index(i)]));
            if frequency > maximum {
                maximum = frequency;
                mode = i;
            }
        }
        let mut global_level: f64 = baseline;
        let mut dark_level: f64 = baseline;
        let mut light_level: f64 = baseline;
        let _policy: i64 = 0_i64;
        for policy in 0_i64..3_i64 {
            if perf_counter() >= deadline {
                return -1_i64;
            }
            let first_bin: i64 = if policy == 2_i64 { mode } else { 0_i64 };
            let last_bin: i64 = if policy == 1_i64 { mode } else { 255_i64 };
            let mut total: i64 = 0_i64;
            let mut weighted: i64 = 0_i64;
            for i in first_bin..(last_bin + 1_i64) {
                frequency = to_i64(&(histogram[crate::numeric::checked_scratch_index(i)]));
                total += frequency;
                weighted += i * frequency;
            }
            let mut left: i64 = 0_i64;
            let mut left_sum: i64 = 0_i64;
            let mut best: f64 = -1.0_f64;
            let mut first: i64 = 0_i64;
            let mut last: i64 = 0_i64;
            for i in first_bin..last_bin {
                if (({ let __barry_left: i64 = i; let __barry_right: i64 = 64_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                    return -1_i64;
                }
                frequency = to_i64(&(histogram[crate::numeric::checked_scratch_index(i)]));
                left += frequency;
                left_sum += i * frequency;
                let right: i64 = total - left;
                if (left > 0_i64) && (right > 0_i64) {
                    let delta: i64 = (left_sum * total) - (weighted * left);
                    let score: f64 = ((to_f64(&(delta)) * to_f64(&(delta))) as f64) / (to_f64(&((left * right))) as f64);
                    if score > best {
                        best = score;
                        first = i;
                        last = i;
                    } else if (score == best) && (i == (last + 1_i64)) {
                        last = i;
                    }
                }
            }
            let mut level: f64 = global_level;
            if best >= 0.0_f64 {
                level = (0.5_f64 * to_f64(&((first + last)))) + 0.5_f64;
            }
            if policy == 0_i64 {
                global_level = level;
            } else if policy == 1_i64 {
                dark_level = level;
            } else {
                light_level = level;
            }
        }
        if perf_counter() >= deadline {
            return -1_i64;
        }
        if (global_level == baseline) && (dark_level == baseline) && (light_level == baseline) {
            return 0_i64;
        }
        { let __barry_value = global_level; let __barry_index = crate::numeric::checked_scratch_index(0_i64); out[__barry_index] = __barry_value; };
        { let __barry_value = dark_level; let __barry_index = crate::numeric::checked_scratch_index(1_i64); out[__barry_index] = __barry_value; };
        { let __barry_value = light_level; let __barry_index = crate::numeric::checked_scratch_index(2_i64); out[__barry_index] = __barry_value; };
        return 1_i64;
    }

    /// Write thresholded foreground run endpoints for one source row, respecting normal/inverted polarity and a 642-entry endpoint workspace.
    pub fn row_runs(&self, frame: &[f64], offset: i64, count: i64, threshold: f64, ends: &mut [i64], deadline: f64, polarity: i64) -> i64 {
assert!(!self.closed, "Data Matrix numerical backend is closed");
assert!(count >= 1 && count <= 640 && offset >= 0 && offset <= 409600 && count <= 409600 - offset, "invalid Data Matrix numerical extent");
assert!(frame.len() >= (offset + count) as usize && ends.len() >= (642) as usize, "short Data Matrix numerical buffers");

        if self.closed {
            panic!("{}", "Data Matrix numerical backend is closed".to_string());
        }
        if (count < 1_i64) || (count > 640_i64) || (offset < 0_i64) || ((offset + count) > 409600_i64) {
            panic!("{}", "invalid Data Matrix run layout".to_string());
        }
        if perf_counter() >= deadline {
            return -1_i64;
        }
        let mut used: i64 = 0_i64;
        let mut previous: bool = false;
        let _i: i64 = 0_i64;
        for i in 0_i64..count {
            let mut black: bool = to_f64(&(frame[crate::numeric::checked_scratch_index(offset + i)])) < threshold;
            if polarity != 0_i64 {
                black = to_f64(&(frame[crate::numeric::checked_scratch_index(offset + i)])) >= threshold;
            }
            if black != previous {
                { let __barry_value = i; let __barry_index = crate::numeric::checked_scratch_index(used); ends[__barry_index] = __barry_value; };
                used += 1_i64;
                previous = black;
            }
        }
        if previous {
            { let __barry_value = count; let __barry_index = crate::numeric::checked_scratch_index(used); ends[__barry_index] = __barry_value; };
            used += 1_i64;
        }
        return if perf_counter() < deadline { { let __barry_left: i64 = used; let __barry_right: i64 = 2_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } } } else { -1_i64 };
    }

    /// Plan expected solid/alternating border module centers for an exact catalog size in normalized symbol coordinates.
    pub fn border_points(&mut self, rows: i64, columns: i64, points: &mut [f64], expected: &mut [i64], deadline: f64) -> i64 {
assert!(!self.closed, "Data Matrix numerical backend is closed");
assert!(points.len() >= (3456) as usize && expected.len() >= (1728) as usize, "short Data Matrix numerical buffers");

        if self.closed {
            panic!("{}", "Data Matrix numerical backend is closed".to_string());
        }
        let mut layout: i64 = -1_i64;
        let _i: i64 = 0_i64;
        for i in 0_i64..30_i64 {
            if (dm_layout(i, 0_i64) == rows) && (dm_layout(i, 1_i64) == columns) {
                layout = i;
            }
        }
        if layout < 0_i64 {
            panic!("{}", "invalid Data Matrix border layout".to_string());
        }
        if perf_counter() >= deadline {
            return -1_i64;
        }
        return { let __barry_arg_0 = layout; let __barry_arg_3 = 0_i64; let __barry_arg_4 = deadline; self._border_plan(__barry_arg_0, &mut *points, &mut *expected, __barry_arg_3, __barry_arg_4) };
    }

    /// Append one layout's region-border sample positions and expected bits at the given output offset.
    pub fn _border_plan(&self, layout: i64, points: &mut [f64], expected: &mut [i64], offset: i64, deadline: f64) -> i64 {
        let rows: i64 = dm_layout(layout, 0_i64);
        let columns: i64 = dm_layout(layout, 1_i64);
        let mut count: i64 = 0_i64;
        let _edge: i64 = 0_i64;
        let _i: i64 = 0_i64;
        let _sample: i64 = 0_i64;
        for edge in 0_i64..4_i64 {
            let cells: i64 = if ({ let __barry_left: i64 = edge; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64 { columns } else { rows };
            for i in 0_i64..cells {
                if (({ let __barry_left: i64 = i; let __barry_right: i64 = 32_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                    return -1_i64;
                }
                let bit: i64 = if edge == 0_i64 { 1_i64 - ({ let __barry_left: i64 = i; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) } else { if edge == 1_i64 { { let __barry_left: i64 = i; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } } } else { 1_i64 } };
                for sample in 0_i64..3_i64 {
                    let fraction: f64 = if sample == 0_i64 { 0.375_f64 } else { if sample == 1_i64 { 0.5_f64 } else { 0.625_f64 } };
                    let u: f64 = if ({ let __barry_left: i64 = edge; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64 { ((to_f64(&(i)) + fraction) as f64) / (to_f64(&(columns)) as f64) } else { if edge == 1_i64 { 1.0_f64 - ((0.5_f64 as f64) / (to_f64(&(columns)) as f64)) } else { (0.5_f64 as f64) / (to_f64(&(columns)) as f64) } };
                    let v: f64 = if ({ let __barry_left: i64 = edge; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) != 0_i64 { ((to_f64(&(i)) + fraction) as f64) / (to_f64(&(rows)) as f64) } else { if edge == 0_i64 { (0.5_f64 as f64) / (to_f64(&(rows)) as f64) } else { 1.0_f64 - ((0.5_f64 as f64) / (to_f64(&(rows)) as f64)) } };
                    let px: f64 = u * 144.0_f64;
                    let py: f64 = v * 144.0_f64;
                    let p: i64 = offset + count;
                    { let __barry_value = px; let __barry_index = crate::numeric::checked_scratch_index(2_i64 * p); points[__barry_index] = __barry_value; };
                    { let __barry_value = py; let __barry_index = crate::numeric::checked_scratch_index((2_i64 * p) + 1_i64); points[__barry_index] = __barry_value; };
                    { let __barry_value = bit; let __barry_index = crate::numeric::checked_scratch_index(p); expected[__barry_index] = __barry_value; };
                    count += 1_i64;
                }
            }
        }
        if perf_counter() >= deadline {
            return -1_i64;
        }
        return count;
    }

    /// Reduce valid border samples into disagreement, threshold, contrast and polarity output slots.
    pub fn border_metrics(&mut self, values: &[f64], valid: &[i64], expected: &[i64], count: i64, out: &mut [f64], deadline: f64, rows: i64, columns: i64) -> bool {
assert!(!self.closed, "Data Matrix numerical backend is closed");
assert!(count >= 1 && count <= 1728 && rows >= 1 && rows <= 144 && columns >= 1 && columns <= 144, "invalid Data Matrix numerical extent");
assert!(values.len() >= (count) as usize && valid.len() >= (count) as usize && expected.len() >= (count) as usize && out.len() >= (4) as usize, "short Data Matrix numerical buffers");

        if self.closed {
            panic!("{}", "Data Matrix numerical backend is closed".to_string());
        }
        if (count < 1_i64) || (count > 1728_i64) {
            panic!("{}", "invalid Data Matrix border count".to_string());
        }
        if (dm_size_index(rows, columns) < 0_i64) || (count != (6_i64 * (rows + columns))) {
            panic!("{}", "invalid Data Matrix border dimensions".to_string());
        }
        { let __barry_value = 1.0_f64; let __barry_index = crate::numeric::checked_scratch_index(0_i64); out[__barry_index] = __barry_value; };
        { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(1_i64); out[__barry_index] = __barry_value; };
        { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(2_i64); out[__barry_index] = __barry_value; };
        { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(3_i64); out[__barry_index] = __barry_value; };
        return { let __barry_arg_3 = 0_i64; let __barry_arg_4 = count; let __barry_arg_5 = rows; let __barry_arg_6 = columns; let __barry_arg_8 = 0_i64; let __barry_arg_9 = deadline; self._border_kernel(&*values, &*valid, &*expected, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, &mut *out, __barry_arg_8, __barry_arg_9) };
    }

    /// Compare expected black/white groups while accounting for validity and polarity; write one four-value metric record.
    pub fn _border_kernel(&self, values: &[f64], valid: &[i64], expected: &[i64], offset: i64, count: i64, rows: i64, columns: i64, out: &mut [f64], out_offset: i64, deadline: f64) -> bool {
        let mut black_sum: f64 = 0.0_f64;
        let mut white_sum: f64 = 0.0_f64;
        let mut blacks: i64 = 0_i64;
        let mut whites: i64 = 0_i64;
        let mut invalid: bool = false;
        let _i: i64 = 0_i64;
        let mut p: i64;
        for i in 0_i64..count {
            if (({ let __barry_left: i64 = i; let __barry_right: i64 = 64_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return false;
            }
            p = offset + i;
            let bit: i64 = to_i64(&(expected[crate::numeric::checked_scratch_index(p)]));
            if (bit != 0_i64) && (bit != 1_i64) {
                panic!("{}", "invalid Data Matrix expected border bit".to_string());
            }
            let value: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(p)]));
            if (to_i64(&(valid[crate::numeric::checked_scratch_index(p)])) == 0_i64) || (!f64_isfinite(value)) {
                invalid = true;
            }
            if bit != 0_i64 {
                black_sum += value;
                if !f64_isfinite(black_sum) {
                    invalid = true;
                }
                blacks += 1_i64;
            } else {
                white_sum += value;
                if !f64_isfinite(white_sum) {
                    invalid = true;
                }
                whites += 1_i64;
            }
        }
        if invalid || (blacks == 0_i64) || (whites == 0_i64) {
            return perf_counter() < deadline;
        }
        let black: f64 = (black_sum as f64) / (to_f64(&(blacks)) as f64);
        let white: f64 = (white_sum as f64) / (to_f64(&(whites)) as f64);
        if (!f64_isfinite(black)) || (!f64_isfinite(white)) {
            return perf_counter() < deadline;
        }
        let signed_contrast: f64 = white - black;
        let contrast: f64 = to_f64(&((signed_contrast).abs()));
        if (!f64_isfinite(contrast)) || (contrast < 24.0_f64) {
            return perf_counter() < deadline;
        }
        let threshold: f64 = (black + white) * 0.5_f64;
        if !f64_isfinite(threshold) {
            return perf_counter() < deadline;
        }
        let polarity: i64 = if signed_contrast < 0.0_f64 { 1_i64 } else { 0_i64 };
        let mut black_error: i64 = 0_i64;
        let mut white_error: i64 = 0_i64;
        let mut edge_stop: i64 = 3_i64 * columns;
        let mut edge: i64 = 0_i64;
        let mut edge_blacks: i64 = 0_i64;
        let mut edge_whites: i64 = 0_i64;
        let mut edge_black_error: i64 = 0_i64;
        let mut edge_white_error: i64 = 0_i64;
        let mut worst_edge: f64 = 0.0_f64;
        for i in 0_i64..count {
            if (({ let __barry_left: i64 = i; let __barry_right: i64 = 64_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return false;
            }
            p = offset + i;
            let mut ink: bool = to_f64(&(values[crate::numeric::checked_scratch_index(p)])) < threshold;
            if polarity != 0_i64 {
                ink = to_f64(&(values[crate::numeric::checked_scratch_index(p)])) > threshold;
            }
            if to_i64(&(expected[crate::numeric::checked_scratch_index(p)])) != 0_i64 {
                if !ink {
                    black_error += 1_i64;
                    edge_black_error += 1_i64;
                }
                edge_blacks += 1_i64;
            } else {
                if ink {
                    white_error += 1_i64;
                    edge_white_error += 1_i64;
                }
                edge_whites += 1_i64;
            }
            if (i + 1_i64) == edge_stop {
                let mut edge_error: f64 = 0.0_f64;
                if edge_blacks == 0_i64 {
                    edge_error = (to_f64(&(edge_white_error)) as f64) / (to_f64(&(edge_whites)) as f64);
                } else if edge_whites == 0_i64 {
                    edge_error = (to_f64(&(edge_black_error)) as f64) / (to_f64(&(edge_blacks)) as f64);
                } else {
                    edge_error = (((0.5_f64 * to_f64(&(edge_black_error))) as f64) / (to_f64(&(edge_blacks)) as f64)) + (((0.5_f64 * to_f64(&(edge_white_error))) as f64) / (to_f64(&(edge_whites)) as f64));
                }
                let next_worst: f64 = maximum(worst_edge, edge_error);
                worst_edge = next_worst;
                edge += 1_i64;
                edge_stop += 3_i64 * (if ({ let __barry_left: i64 = edge; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64 { columns } else { rows });
                edge_blacks = 0_i64;
                edge_whites = 0_i64;
                edge_black_error = 0_i64;
                edge_white_error = 0_i64;
            }
        }
        if perf_counter() >= deadline {
            return false;
        }
        let global_error: f64 = (((0.5_f64 * to_f64(&(black_error))) as f64) / (to_f64(&(blacks)) as f64)) + (((0.5_f64 * to_f64(&(white_error))) as f64) / (to_f64(&(whites)) as f64));
        let error: f64 = maximum(global_error, worst_edge);
        let polarity_value: f64 = to_f64(&(polarity));
        { let __barry_value = error; let __barry_index = crate::numeric::checked_scratch_index(out_offset); out[__barry_index] = __barry_value; };
        { let __barry_value = threshold; let __barry_index = crate::numeric::checked_scratch_index(out_offset + 1_i64); out[__barry_index] = __barry_value; };
        { let __barry_value = contrast; let __barry_index = crate::numeric::checked_scratch_index(out_offset + 2_i64); out[__barry_index] = __barry_value; };
        { let __barry_value = polarity_value; let __barry_index = crate::numeric::checked_scratch_index(out_offset + 3_i64); out[__barry_index] = __barry_value; };
        return true;
    }

    /// Concatenate plans for at most 30 layout IDs, recording prefix offsets; negative layout IDs represent skipped hypotheses.
    pub fn catalog_points(&mut self, layouts: &[i64], sets: i64, points: &mut [f64], expected: &mut [i64], offsets: &mut [i64], deadline: f64) -> i64 {
assert!(!self.closed, "Data Matrix numerical backend is closed");
assert!(sets >= 0 && sets <= 30, "invalid Data Matrix numerical extent");
assert!(layouts.len() >= (sets) as usize && points.len() >= (34752) as usize && expected.len() >= (17376) as usize && offsets.len() >= (sets + 1) as usize, "short Data Matrix numerical buffers");









        if self.closed {
            panic!("{}", "Data Matrix numerical backend is closed".to_string());
        }
        if (sets < 0_i64) || (sets > 30_i64) || (deadline != deadline) {
            panic!("{}", "invalid Data Matrix catalog".to_string());
        }
        let _i: i64 = 0_i64;
        let mut required: i64 = 0_i64;
        let mut layout: i64;
        for i in 0_i64..sets {
            layout = to_i64(&(layouts[crate::numeric::checked_scratch_index(i)]));
            if (layout < (-1_i64)) || (layout >= 30_i64) {
                panic!("{}", "invalid Data Matrix catalog layout".to_string());
            }
            if layout >= 0_i64 {
                required += 6_i64 * (dm_layout(layout, 0_i64) + dm_layout(layout, 1_i64));
                if required > 17376_i64 {
                    panic!("{}", "invalid Data Matrix catalog capacity".to_string());
                }
            }
        }
        let mut total: i64 = 0_i64;
        { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(0_i64); offsets[__barry_index] = __barry_value; };
        for i in 0_i64..sets {
            if perf_counter() >= deadline {
                return -1_i64;
            }
            layout = to_i64(&(layouts[crate::numeric::checked_scratch_index(i)]));
            if layout >= 0_i64 {
                let mut source: i64 = -1_i64;
                let _previous: i64 = 0_i64;
                for previous in 0_i64..i {
                    if to_i64(&(layouts[crate::numeric::checked_scratch_index(previous)])) == layout {
                        source = to_i64(&(offsets[crate::numeric::checked_scratch_index(previous)]));
                        break;
                    }
                }
                let mut count: i64 = 0_i64;
                if source < 0_i64 {
                    count = { let __barry_arg_0 = layout; let __barry_arg_3 = total; let __barry_arg_4 = deadline; self._border_plan(__barry_arg_0, &mut *points, &mut *expected, __barry_arg_3, __barry_arg_4) };
                    if count < 0_i64 {
                        return -1_i64;
                    }
                } else {
                    let _edge: i64 = 0_i64;
                    let _cell: i64 = 0_i64;
                    let _sample: i64 = 0_i64;
                    for edge in 0_i64..4_i64 {
                        let cells: i64 = dm_layout(layout, if ({ let __barry_left: i64 = edge; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64 { 1_i64 } else { 0_i64 });
                        for cell in 0_i64..cells {
                            if (({ let __barry_left: i64 = cell; let __barry_right: i64 = 32_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                                return -1_i64;
                            }
                            for _sample in 0_i64..3_i64 {
                                let src: i64 = source + count;
                                let dst: i64 = total + count;
                                { let __barry_value = to_f64(&(points[crate::numeric::checked_scratch_index(2_i64 * src)])); let __barry_index = crate::numeric::checked_scratch_index(2_i64 * dst); points[__barry_index] = __barry_value; };
                                { let __barry_value = to_f64(&(points[crate::numeric::checked_scratch_index((2_i64 * src) + 1_i64)])); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * dst) + 1_i64); points[__barry_index] = __barry_value; };
                                { let __barry_value = to_i64(&(expected[crate::numeric::checked_scratch_index(src)])); let __barry_index = crate::numeric::checked_scratch_index(dst); expected[__barry_index] = __barry_value; };
                                count += 1_i64;
                            }
                        }
                    }
                    if perf_counter() >= deadline {
                        return -1_i64;
                    }
                }
                total += count;
            }
            { let __barry_value = total; let __barry_index = crate::numeric::checked_scratch_index(i + 1_i64); offsets[__barry_index] = __barry_value; };
        }
        if perf_counter() >= deadline {
            return -1_i64;
        }
        return total;
    }

    /// Reduce concatenated border observations into four metrics per layout and return the completed prefix count.
    pub fn catalog_metrics(&mut self, values: &[f64], valid: &[i64], expected: &[i64], layouts: &[i64], offsets: &[i64], sets: i64, out: &mut [f64], deadline: f64) -> i64 {
assert!(!self.closed, "Data Matrix numerical backend is closed");
assert!(sets >= 0 && sets <= 30, "invalid Data Matrix numerical extent");
assert!(values.len() >= (17376) as usize && valid.len() >= (17376) as usize && expected.len() >= (17376) as usize && layouts.len() >= (sets) as usize && offsets.len() >= (sets + 1) as usize && out.len() >= (4 * sets) as usize, "short Data Matrix numerical buffers");













        if self.closed {
            panic!("{}", "Data Matrix numerical backend is closed".to_string());
        }
        if (sets < 0_i64) || (sets > 30_i64) || (deadline != deadline) {
            panic!("{}", "invalid Data Matrix catalog".to_string());
        }
        if offsets[crate::numeric::checked_scratch_index(0_i64)] != 0_i64 {
            panic!("{}", "invalid Data Matrix catalog offsets".to_string());
        }
        let _i: i64 = 0_i64;
        let mut begin: i64;
        let mut layout: i64;
        for i in 0_i64..sets {
            layout = to_i64(&(layouts[crate::numeric::checked_scratch_index(i)]));
            begin = to_i64(&(offsets[crate::numeric::checked_scratch_index(i)]));
            let end: i64 = to_i64(&(offsets[crate::numeric::checked_scratch_index(i + 1_i64)]));
            let mut wanted: i64 = 0_i64;
            if (layout < (-1_i64)) || (layout >= 30_i64) {
                panic!("{}", "invalid Data Matrix catalog layout".to_string());
            }
            if layout >= 0_i64 {
                wanted = 6_i64 * (dm_layout(layout, 0_i64) + dm_layout(layout, 1_i64));
            }
            if (begin < 0_i64) || (end < begin) || (end > 17376_i64) || ((end - begin) != wanted) {
                panic!("{}", "invalid Data Matrix catalog offsets".to_string());
            }
        }
        for i in 0_i64..sets {
            { let __barry_value = 1.0_f64; let __barry_index = crate::numeric::checked_scratch_index(4_i64 * i); out[__barry_index] = __barry_value; };
            { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index((4_i64 * i) + 1_i64); out[__barry_index] = __barry_value; };
            { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index((4_i64 * i) + 2_i64); out[__barry_index] = __barry_value; };
            { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index((4_i64 * i) + 3_i64); out[__barry_index] = __barry_value; };
        }
        for i in 0_i64..sets {
            if perf_counter() >= deadline {
                return i;
            }
            layout = to_i64(&(layouts[crate::numeric::checked_scratch_index(i)]));
            if layout >= 0_i64 {
                begin = to_i64(&(offsets[crate::numeric::checked_scratch_index(i)]));
                let count: i64 = to_i64(&(offsets[crate::numeric::checked_scratch_index(i + 1_i64)])) - begin;
                let rows: i64 = dm_layout(layout, 0_i64);
                let columns: i64 = dm_layout(layout, 1_i64);
                let completed: bool = { let __barry_arg_3 = begin; let __barry_arg_4 = count; let __barry_arg_5 = rows; let __barry_arg_6 = columns; let __barry_arg_8 = 4_i64 * i; let __barry_arg_9 = deadline; self._border_kernel(&*values, &*valid, &*expected, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, &mut *out, __barry_arg_8, __barry_arg_9) };
                if !completed {
                    return i;
                }
            }
            if perf_counter() >= deadline {
                return i;
            }
        }
        return sets;
    }

    /// Generate image-space normal-track sample points around along-edge positions into caller-provided interleaved x/y storage.
    pub fn refit_tracks(&self, x: f64, y: f64, dx: f64, dy: f64, nx: f64, ny: f64, alongs: &[f64], start: i64, tracks: i64, radius: f64, samples: i64, points: &mut [f64], deadline: f64) -> bool {
assert!(!self.closed, "Data Matrix numerical backend is closed");
assert!(start >= 0 && start < 24 && tracks >= 1 && tracks <= 24 - start && samples >= 2 && samples <= 2048 && tracks <= 2048 / samples, "invalid Data Matrix numerical extent");
assert!(alongs.len() >= (24) as usize && points.len() >= (2 * tracks * samples) as usize, "short Data Matrix numerical buffers");





        if self.closed {
            panic!("{}", "Data Matrix numerical backend is closed".to_string());
        }
        if (start < 0_i64) || (start >= 24_i64) || (tracks < 1_i64) || ((start + tracks) > 24_i64) || (samples < 2_i64) || (samples > 2048_i64) || ((tracks * samples) > 2048_i64) || (!f64_isfinite(radius)) || (radius <= 0.0_f64) {
            panic!("{}", "invalid Data Matrix refit dimensions".to_string());
        }
        if (!f64_isfinite(x)) || (!f64_isfinite(y)) || (!f64_isfinite(dx)) || (!f64_isfinite(dy)) || (!f64_isfinite(nx)) || (!f64_isfinite(ny)) || ((dx == 0.0_f64) && (dy == 0.0_f64)) || ((nx == 0.0_f64) && (ny == 0.0_f64)) {
            panic!("{}", "invalid Data Matrix refit geometry".to_string());
        }
        if deadline != deadline {
            panic!("{}", "invalid Data Matrix source deadline".to_string());
        }
        let _t: i64 = 0_i64;
        let _j: i64 = 0_i64;
        let _pass_index: i64 = 0_i64;
        let mut along: f64;
        for t in 0_i64..tracks {
            along = to_f64(&(alongs[crate::numeric::checked_scratch_index(start + t)]));
            if !f64_isfinite(along) {
                panic!("{}", "invalid Data Matrix refit along".to_string());
            }
        }
        if perf_counter() >= deadline {
            return false;
        }
        let step: f64 = ((2.0_f64 * radius) as f64) / (to_f64(&((samples - 1_i64))) as f64);
        if !f64_isfinite(step) {
            return false;
        }
        for pass_index in 0_i64..2_i64 {
            for t in 0_i64..tracks {
                along = to_f64(&(alongs[crate::numeric::checked_scratch_index(start + t)]));
                let base_x: f64 = x + (dx * along);
                let base_y: f64 = y + (dy * along);
                for j in 0_i64..samples {
                    if (({ let __barry_left: i64 = j; let __barry_right: i64 = 128_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                        return false;
                    }
                    let distance: f64 = radius - (to_f64(&(j)) * step);
                    let px: f64 = base_x + (nx * distance);
                    let py: f64 = base_y + (ny * distance);
                    if (!f64_isfinite(distance)) || (!f64_isfinite(px)) || (!f64_isfinite(py)) {
                        return false;
                    }
                    if pass_index == 1_i64 {
                        let p: i64 = (t * samples) + j;
                        { let __barry_value = px; let __barry_index = crate::numeric::checked_scratch_index(2_i64 * p); points[__barry_index] = __barry_value; };
                        { let __barry_value = py; let __barry_index = crate::numeric::checked_scratch_index((2_i64 * p) + 1_i64); points[__barry_index] = __barry_value; };
                    }
                }
            }
        }
        return perf_counter() < deadline;
    }

    /// Dispatch scalar edge observation while preserving fixed workspace and the caller absolute deadline.
    #[inline]
    pub fn refit_observations(&self, values: &[f64], valid: &[i64], samples: i64, start: i64, tracks: i64, radius: f64, polarity: i64, infer: bool, observe_first: bool, first_threshold: f64, dark_quiet: i64, light_quiet: i64, offsets: &mut [f64], alongs: &mut [f64], count: i64, state: &mut [f64], deadline: f64) -> i64 {
        self.refit_observations_scalar(values, valid, samples, start, tracks, radius,
            polarity, infer, observe_first, first_threshold, dark_quiet, light_quiet,
            offsets, alongs, count, state, deadline)
    }

    /// Locate threshold crossings on valid normal tracks, accumulating offset/along observations and quiet-side state.
    pub(crate) fn refit_observations_scalar(&self, values: &[f64], valid: &[i64], samples: i64, start: i64, tracks: i64, radius: f64, polarity: i64, infer: bool, observe_first: bool, first_threshold: f64, mut dark_quiet: i64, mut light_quiet: i64, offsets: &mut [f64], alongs: &mut [f64], mut count: i64, state: &mut [f64], deadline: f64) -> i64 {
assert!(!self.closed, "Data Matrix numerical backend is closed");
assert!(start >= 0 && start < 24 && tracks >= 1 && tracks <= 24 - start && samples >= 2 && samples <= 2048 && tracks <= 2048 / samples && polarity >= 0 && polarity <= 1 && dark_quiet >= 0 && dark_quiet <= 24 && light_quiet >= 0 && light_quiet <= 24 && dark_quiet + light_quiet <= 24 && count >= 0 && count <= start, "invalid Data Matrix numerical extent");
assert!(values.len() >= (tracks * samples) as usize && valid.len() >= (tracks * samples) as usize && offsets.len() >= (24) as usize && alongs.len() >= (24) as usize && state.len() >= (2) as usize, "short Data Matrix numerical buffers");











        if self.closed {
            panic!("{}", "Data Matrix numerical backend is closed".to_string());
        }
        if (start < 0_i64) || (start >= 24_i64) || (tracks < 1_i64) || ((start + tracks) > 24_i64) || (samples < 2_i64) || (samples > 2048_i64) || ((tracks * samples) > 2048_i64) || (!f64_isfinite(radius)) || (radius <= 0.0_f64) || (!f64_isfinite(first_threshold)) || (polarity < 0_i64) || (polarity > 1_i64) || (dark_quiet < 0_i64) || (light_quiet < 0_i64) || ((dark_quiet + light_quiet) > 24_i64) || (count < 0_i64) || (count > start) {
            panic!("{}", "invalid Data Matrix refit observation".to_string());
        }
        if deadline != deadline {
            panic!("{}", "invalid Data Matrix source deadline".to_string());
        }
        let mut dark_value: f64 = to_f64(&(dark_quiet));
        let mut light_value: f64 = to_f64(&(light_quiet));
        { let __barry_value = dark_value; let __barry_index = crate::numeric::checked_scratch_index(0_i64); state[__barry_index] = __barry_value; };
        { let __barry_value = light_value; let __barry_index = crate::numeric::checked_scratch_index(1_i64); state[__barry_index] = __barry_value; };
        let _t: i64 = 0_i64;
        let _j: i64 = 0_i64;
        for t in 0_i64..tracks {
            if perf_counter() >= deadline {
                return -1_i64;
            }
            let base: i64 = t * samples;
            let mut low: f64 = 255.0_f64;
            let mut high: f64 = 0.0_f64;
            let mut bad: bool = false;
            let mut p: i64;
            for j in 0_i64..samples {
                if (({ let __barry_left: i64 = j; let __barry_right: i64 = 128_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                    return -1_i64;
                }
                p = base + j;
                if valid[crate::numeric::checked_scratch_index(p)] != 0_i64 {
                    let value: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(p)]));
                    if !f64_isfinite(value) {
                        bad = true;
                        break;
                    }
                    let next_low: f64 = minimum(low, value);
                    let next_high: f64 = maximum(high, value);
                    low = next_low;
                    high = next_high;
                }
            }
            let contrast: f64 = high - low;
            let threshold: f64 = (high + low) * 0.5_f64;
            if bad || (!f64_isfinite(contrast)) || (!f64_isfinite(threshold)) {
                continue;
            }
            let qualified: bool = contrast >= 24.0_f64;
            let mut profile_polarity: i64 = polarity;
            let mut vote: bool = qualified && (infer || observe_first);
            let mut vote_threshold: f64 = threshold;
            if (!qualified) && observe_first && (valid[crate::numeric::checked_scratch_index(base)] != 0_i64) {
                vote = if polarity == 0_i64 { values[crate::numeric::checked_scratch_index(base)] >= first_threshold } else { values[crate::numeric::checked_scratch_index(base)] < first_threshold };
                vote_threshold = first_threshold;
            }
            if vote && (valid[crate::numeric::checked_scratch_index(base)] != 0_i64) {
                if values[crate::numeric::checked_scratch_index(base)] < vote_threshold {
                    dark_quiet += 1_i64;
                } else {
                    light_quiet += 1_i64;
                }
                if infer && qualified {
                    profile_polarity = if dark_quiet > light_quiet { 1_i64 } else { 0_i64 };
                }
                dark_value = to_f64(&(dark_quiet));
                light_value = to_f64(&(light_quiet));
                { let __barry_value = dark_value; let __barry_index = crate::numeric::checked_scratch_index(0_i64); state[__barry_index] = __barry_value; };
                { let __barry_value = light_value; let __barry_index = crate::numeric::checked_scratch_index(1_i64); state[__barry_index] = __barry_value; };
            }
            if !qualified {
                continue;
            }
            for j in 1_i64..samples {
                if (({ let __barry_left: i64 = j; let __barry_right: i64 = 128_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                    return -1_i64;
                }
                p = base + j;
                if (valid[crate::numeric::checked_scratch_index(p - 1_i64)] == 0_i64) || (valid[crate::numeric::checked_scratch_index(p)] == 0_i64) {
                    continue;
                }
                let before: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(p - 1_i64)]));
                let after: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(p)]));
                let enters: bool = if profile_polarity == 0_i64 { (before >= threshold) && (after < threshold) } else { (before <= threshold) && (after > threshold) };
                if enters {
                    let numerator: f64 = threshold - before;
                    let denominator: f64 = after - before;
                    let step: f64 = ((2.0_f64 * radius) as f64) / (to_f64(&((samples - 1_i64))) as f64);
                    if (!f64_isfinite(numerator)) || (!f64_isfinite(denominator)) || (!f64_isfinite(step)) {
                        break;
                    }
                    let fraction: f64 = (numerator as f64) / (denominator as f64);
                    let crossing: f64 = radius - ((to_f64(&((j - 1_i64))) + fraction) * step);
                    if !f64_isfinite(crossing) {
                        break;
                    }
                    if perf_counter() >= deadline {
                        return -1_i64;
                    }
                    let original_along: f64 = to_f64(&(alongs[crate::numeric::checked_scratch_index(start + t)]));
                    { let __barry_value = crossing; let __barry_index = crate::numeric::checked_scratch_index(count); offsets[__barry_index] = __barry_value; };
                    { let __barry_value = original_along; let __barry_index = crate::numeric::checked_scratch_index(count); alongs[__barry_index] = __barry_value; };
                    count += 1_i64;
                    break;
                }
            }
        }
        if perf_counter() >= deadline {
            return -1_i64;
        }
        return count;
    }

    /// Dispatch scalar clock-track voting without changing sample order or arithmetic.
    #[inline]
    pub fn clock_votes(&self, values: &[f64], valid: &[i64], samples: i64, start: i64, tracks: i64, alongs: &[f64], length: f64, radius: f64, polarity: i64, tolerance: f64, votes: &mut [i64], first: &mut [f64], last: &mut [f64], work: &mut [i64], deadline: f64) -> bool {
        self.clock_votes_scalar(values, valid, samples, start, tracks, alongs, length,
            radius, polarity, tolerance, votes, first, last, work, deadline)
    }

    /// Accumulate alternating-border transition votes by candidate clock count, retaining first/last evidence positions.
    pub(crate) fn clock_votes_scalar(&self, values: &[f64], valid: &[i64], samples: i64, start: i64, tracks: i64, alongs: &[f64], length: f64, radius: f64, polarity: i64, tolerance: f64, votes: &mut [i64], first: &mut [f64], last: &mut [f64], work: &mut [i64], deadline: f64) -> bool {
assert!(!self.closed, "Data Matrix numerical backend is closed");
assert!(start >= 0 && start < 24 && tracks >= 1 && tracks <= 24 - start && samples >= 2 && samples <= 2048 && tracks <= 2048 / samples && polarity >= 0 && polarity <= 1, "invalid Data Matrix numerical extent");
assert!(values.len() >= (tracks * samples) as usize && valid.len() >= (tracks * samples) as usize && alongs.len() >= (24) as usize && votes.len() >= (1025) as usize && first.len() >= (1025) as usize && last.len() >= (1025) as usize && work.len() >= (1026) as usize, "short Data Matrix numerical buffers");















        if self.closed {
            panic!("{}", "Data Matrix numerical backend is closed".to_string());
        }
        if (start < 0_i64) || (start >= 24_i64) || (tracks < 1_i64) || ((start + tracks) > 24_i64) || (samples < 2_i64) || (samples > 2048_i64) || ((tracks * samples) > 2048_i64) || (polarity < 0_i64) || (polarity > 1_i64) || (!f64_isfinite(length)) || (length <= 0.0_f64) || (!f64_isfinite(radius)) || (radius <= 0.0_f64) || (!f64_isfinite(tolerance)) || (tolerance <= 0.0_f64) {
            panic!("{}", "invalid Data Matrix clock dimensions".to_string());
        }
        if deadline != deadline {
            panic!("{}", "invalid Data Matrix source deadline".to_string());
        }
        let _t: i64 = 0_i64;
        let _j: i64 = 0_i64;
        let _k: i64 = 0_i64;
        let mut along: f64;
        for t in 0_i64..tracks {
            along = to_f64(&(alongs[crate::numeric::checked_scratch_index(start + t)]));
            if (!f64_isfinite(along)) || (along <= 0.0_f64) || (along > length) {
                panic!("{}", "invalid Data Matrix clock along".to_string());
            }
        }
        let slope_denominator: f64 = 0.35_f64 * length;
        if slope_denominator == 0.0_f64 {
            return false;
        }
        let slope_max: f64 = (((2.0_f64 * radius) + (2.0_f64 * tolerance)) as f64) / (slope_denominator as f64);
        let slope_min: f64 = -slope_max;
        let slope_step: f64 = ((2.0_f64 * slope_max) as f64) / (1024.0_f64 as f64);
        let profile_step: f64 = ((2.0_f64 * radius) as f64) / (to_f64(&((samples - 1_i64))) as f64);
        if (!f64_isfinite(slope_max)) || (!f64_isfinite(slope_step)) || (slope_step <= 0.0_f64) || (!f64_isfinite(profile_step)) {
            return false;
        }
        if start == 0_i64 {
            for k in 0_i64..1025_i64 {
                { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(k); votes[__barry_index] = __barry_value; };
                { let __barry_value = length; let __barry_index = crate::numeric::checked_scratch_index(k); first[__barry_index] = __barry_value; };
                { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(k); last[__barry_index] = __barry_value; };
            }
        }
        for t in 0_i64..tracks {
            if perf_counter() >= deadline {
                return false;
            }
            for k in 0_i64..1026_i64 {
                { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(k); work[__barry_index] = __barry_value; };
            }
            along = to_f64(&(alongs[crate::numeric::checked_scratch_index(start + t)]));
            let base: i64 = t * samples;
            let mut low: f64 = 255.0_f64;
            let mut high: f64 = 0.0_f64;
            let mut bad: bool = false;
            let mut p: i64;
            for j in 0_i64..samples {
                if (({ let __barry_left: i64 = j; let __barry_right: i64 = 128_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                    return false;
                }
                p = base + j;
                if valid[crate::numeric::checked_scratch_index(p)] != 0_i64 {
                    let value: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(p)]));
                    if !f64_isfinite(value) {
                        bad = true;
                        break;
                    }
                    let next_low: f64 = minimum(low, value);
                    let next_high: f64 = maximum(high, value);
                    low = next_low;
                    high = next_high;
                }
            }
            let contrast: f64 = high - low;
            let threshold: f64 = (high + low) * 0.5_f64;
            if bad || (!f64_isfinite(contrast)) || (!f64_isfinite(threshold)) || (contrast < 24.0_f64) {
                continue;
            }
            for j in 1_i64..samples {
                if (({ let __barry_left: i64 = j; let __barry_right: i64 = 128_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                    return false;
                }
                p = base + j;
                if (valid[crate::numeric::checked_scratch_index(p - 1_i64)] == 0_i64) || (valid[crate::numeric::checked_scratch_index(p)] == 0_i64) {
                    continue;
                }
                let before: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(p - 1_i64)]));
                let after: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(p)]));
                let enters: bool = if polarity == 0_i64 { (before >= threshold) && (after < threshold) } else { (before <= threshold) && (after > threshold) };
                if !enters {
                    continue;
                }
                let numerator: f64 = threshold - before;
                let denominator: f64 = after - before;
                if (!f64_isfinite(numerator)) || (!f64_isfinite(denominator)) {
                    continue;
                }
                let fraction: f64 = (numerator as f64) / (denominator as f64);
                let crossing: f64 = radius - ((to_f64(&((j - 1_i64))) + fraction) * profile_step);
                if !f64_isfinite(crossing) {
                    continue;
                }
                let lower: f64 = (((((crossing - tolerance) as f64) / (along as f64)) - slope_min) as f64) / (slope_step as f64);
                let upper: f64 = (((((crossing + tolerance) as f64) / (along as f64)) - slope_min) as f64) / (slope_step as f64);
                if (!f64_isfinite(lower)) || (!f64_isfinite(upper)) {
                    return false;
                }
                if (upper < 0.0_f64) || (lower > 1024.0_f64) {
                    continue;
                }
                let clipped_lower: f64 = maximum(0.0_f64, lower);
                let clipped_upper: f64 = minimum(1024.0_f64, upper);
                let mut lo: i64 = to_i64(&(clipped_lower));
                let hi: i64 = to_i64(&(clipped_upper));
                if to_f64(&(lo)) < clipped_lower {
                    lo += 1_i64;
                }
                if lo <= hi {
                    let begin_event: i64 = to_i64(&(work[crate::numeric::checked_scratch_index(lo)])) + 1_i64;
                    let end_event: i64 = to_i64(&(work[crate::numeric::checked_scratch_index(hi + 1_i64)])) - 1_i64;
                    { let __barry_value = begin_event; let __barry_index = crate::numeric::checked_scratch_index(lo); work[__barry_index] = __barry_value; };
                    { let __barry_value = end_event; let __barry_index = crate::numeric::checked_scratch_index(hi + 1_i64); work[__barry_index] = __barry_value; };
                }
            }
            let mut coverage: i64 = 0_i64;
            for k in 0_i64..1025_i64 {
                if (({ let __barry_left: i64 = k; let __barry_right: i64 = 128_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                    return false;
                }
                coverage += to_i64(&(work[crate::numeric::checked_scratch_index(k)]));
                { let __barry_value = coverage; let __barry_index = crate::numeric::checked_scratch_index(k); work[__barry_index] = __barry_value; };
                if coverage > 0_i64 {
                    let next_vote: i64 = to_i64(&(votes[crate::numeric::checked_scratch_index(k)])) + 1_i64;
                    let next_first: f64 = minimum(to_f64(&(first[crate::numeric::checked_scratch_index(k)])), along);
                    let next_last: f64 = maximum(to_f64(&(last[crate::numeric::checked_scratch_index(k)])), along);
                    { let __barry_value = next_vote; let __barry_index = crate::numeric::checked_scratch_index(k); votes[__barry_index] = __barry_value; };
                    { let __barry_value = next_first; let __barry_index = crate::numeric::checked_scratch_index(k); first[__barry_index] = __barry_value; };
                    { let __barry_value = next_last; let __barry_index = crate::numeric::checked_scratch_index(k); last[__barry_index] = __barry_value; };
                }
            }
            let final_coverage: i64 = coverage + to_i64(&(work[crate::numeric::checked_scratch_index(1025_i64)]));
            { let __barry_value = final_coverage; let __barry_index = crate::numeric::checked_scratch_index(1025_i64); work[__barry_index] = __barry_value; };
        }
        return perf_counter() < deadline;
    }

    /// Reduce clock votes and endpoint coverage into support metrics under length/radius/tolerance constraints.
    pub fn clock_support(&self, votes: &[i64], first: &[f64], last: &[f64], length: f64, radius: f64, tolerance: f64, out: &mut [f64], deadline: f64) -> bool {
assert!(!self.closed, "Data Matrix numerical backend is closed");
assert!(votes.len() >= (1025) as usize && first.len() >= (1025) as usize && last.len() >= (1025) as usize && out.len() >= (2) as usize, "short Data Matrix numerical buffers");









        if self.closed {
            panic!("{}", "Data Matrix numerical backend is closed".to_string());
        }
        if (!f64_isfinite(length)) || (length <= 0.0_f64) || (!f64_isfinite(radius)) || (radius <= 0.0_f64) || (!f64_isfinite(tolerance)) || (tolerance <= 0.0_f64) {
            panic!("{}", "invalid Data Matrix clock dimensions".to_string());
        }
        if deadline != deadline {
            panic!("{}", "invalid Data Matrix source deadline".to_string());
        }
        { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(0_i64); out[__barry_index] = __barry_value; };
        { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(1_i64); out[__barry_index] = __barry_value; };
        let slope_denominator: f64 = 0.35_f64 * length;
        if slope_denominator == 0.0_f64 {
            return false;
        }
        let slope_max: f64 = (((2.0_f64 * radius) + (2.0_f64 * tolerance)) as f64) / (slope_denominator as f64);
        let slope_min: f64 = -slope_max;
        let step: f64 = ((2.0_f64 * slope_max) as f64) / (1024.0_f64 as f64);
        let required_span: f64 = 0.35_f64 * length;
        if (!f64_isfinite(slope_max)) || (!f64_isfinite(step)) || (step <= 0.0_f64) {
            return false;
        }
        let mut best: i64 = -1_i64;
        let mut best_votes: i64 = 4_i64;
        let _k: i64 = 0_i64;
        for k in 0_i64..1025_i64 {
            if (({ let __barry_left: i64 = k; let __barry_right: i64 = 128_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return false;
            }
            let first_value: f64 = to_f64(&(first[crate::numeric::checked_scratch_index(k)]));
            let last_value: f64 = to_f64(&(last[crate::numeric::checked_scratch_index(k)]));
            let span: f64 = last_value - first_value;
            let band_votes: i64 = to_i64(&(votes[crate::numeric::checked_scratch_index(k)]));
            if (!f64_isfinite(first_value)) || (!f64_isfinite(last_value)) || (!f64_isfinite(span)) {
                return false;
            }
            if (band_votes >= 5_i64) && (span >= required_span) && (band_votes >= best_votes) {
                best = k;
                best_votes = band_votes;
            }
        }
        if (perf_counter() >= deadline) || (best < 0_i64) {
            return false;
        }
        let slope: f64 = slope_min + (to_f64(&(best)) * step);
        let vote_value: f64 = to_f64(&(best_votes));
        if !f64_isfinite(slope) {
            return false;
        }
        { let __barry_value = slope; let __barry_index = crate::numeric::checked_scratch_index(0_i64); out[__barry_index] = __barry_value; };
        { let __barry_value = vote_value; let __barry_index = crate::numeric::checked_scratch_index(1_i64); out[__barry_index] = __barry_value; };
        return true;
    }

    /// Resolve run roots and retain bounded selected components by accumulated area using caller-provided selection buffers.
    pub fn components(&self, parent: &mut [i64], area: &[i64], flags: &[i64], start: i64, count: i64, run_count: i64, selected: &mut [i64], selected_area: &mut [i64], mut selected_count: i64, deadline: f64) -> i64 {
assert!(!self.closed, "Data Matrix numerical backend is closed");
assert!(run_count >= 0 && run_count <= 65536 && start >= 0 && start <= run_count && count >= 0 && count <= 128 && count <= run_count - start && selected_count >= 0 && selected_count <= 128, "invalid Data Matrix numerical extent");
assert!(parent.len() >= (run_count) as usize && area.len() >= (run_count) as usize && flags.len() >= (run_count) as usize && selected.len() >= (128) as usize && selected_area.len() >= (128) as usize, "short Data Matrix numerical buffers");











        if self.closed {
            panic!("{}", "Data Matrix numerical backend is closed".to_string());
        }
        if (run_count < 0_i64) || (run_count > 65536_i64) || (start < 0_i64) || (count < 0_i64) || (count > 128_i64) || ((start + count) > run_count) || (selected_count < 0_i64) || (selected_count > 128_i64) {
            panic!("{}", "invalid Data Matrix component span".to_string());
        }
        if deadline != deadline {
            panic!("{}", "invalid Data Matrix source deadline".to_string());
        }
        if perf_counter() >= deadline {
            return -1_i64;
        }
        let _k: i64 = 0_i64;
        let _i: i64 = 0_i64;
        for k in 0_i64..selected_count {
            if (selected[crate::numeric::checked_scratch_index(k)] < 0_i64) || (selected[crate::numeric::checked_scratch_index(k)] >= start) || (selected_area[crate::numeric::checked_scratch_index(k)] < 0_i64) || (selected_area[crate::numeric::checked_scratch_index(k)] > 409600_i64) {
                panic!("{}", "invalid Data Matrix selected component".to_string());
            }
            if (k > 0_i64) && ((selected_area[crate::numeric::checked_scratch_index(k)] > selected_area[crate::numeric::checked_scratch_index(k - 1_i64)]) || ((selected_area[crate::numeric::checked_scratch_index(k)] == selected_area[crate::numeric::checked_scratch_index(k - 1_i64)]) && (selected[crate::numeric::checked_scratch_index(k)] <= selected[crate::numeric::checked_scratch_index(k - 1_i64)]))) {
                panic!("{}", "invalid Data Matrix selected order".to_string());
            }
        }
        for i in start..(start + count) {
            if perf_counter() >= deadline {
                return -1_i64;
            }
            if (area[crate::numeric::checked_scratch_index(i)] < 0_i64) || (area[crate::numeric::checked_scratch_index(i)] > 409600_i64) || (flags[crate::numeric::checked_scratch_index(i)] < 0_i64) || (flags[crate::numeric::checked_scratch_index(i)] > 15_i64) {
                panic!("{}", "invalid Data Matrix component evidence".to_string());
            }
            let mut root: i64 = i;
            loop {
                let p: i64 = parent[crate::numeric::checked_scratch_index(root)];
                if (p < 0_i64) || (p > root) {
                    panic!("{}", "invalid Data Matrix min-root forest".to_string());
                }
                if p == root {
                    break;
                }
                root = p;
                if perf_counter() >= deadline {
                    return -1_i64;
                }
            }
            { let __barry_value = root; let __barry_index = crate::numeric::checked_scratch_index(i); parent[__barry_index] = __barry_value; };
            if (root != i) || (area[crate::numeric::checked_scratch_index(i)] < 20_i64) || (flags[crate::numeric::checked_scratch_index(i)] == 15_i64) {
                continue;
            }
            let size: i64 = area[crate::numeric::checked_scratch_index(i)];
            if (selected_count == 128_i64) && (size <= selected_area[crate::numeric::checked_scratch_index(127_i64)]) {
                continue;
            }
            let mut position: i64 = selected_count;
            if position > 127_i64 {
                position = 127_i64;
            }
            while (position > 0_i64) && (size > selected_area[crate::numeric::checked_scratch_index(position - 1_i64)]) {
                { let __barry_value = selected[crate::numeric::checked_scratch_index(position - 1_i64)]; let __barry_index = crate::numeric::checked_scratch_index(position); selected[__barry_index] = __barry_value; };
                { let __barry_value = selected_area[crate::numeric::checked_scratch_index(position - 1_i64)]; let __barry_index = crate::numeric::checked_scratch_index(position); selected_area[__barry_index] = __barry_value; };
                position -= 1_i64;
            }
            { let __barry_value = i; let __barry_index = crate::numeric::checked_scratch_index(position); selected[__barry_index] = __barry_value; };
            { let __barry_value = size; let __barry_index = crate::numeric::checked_scratch_index(position); selected_area[__barry_index] = __barry_value; };
            if selected_count < 128_i64 {
                selected_count += 1_i64;
            }
        }
        return if perf_counter() < deadline { selected_count } else { -1_i64 };
    }

    /// Reset a bounded root-to-component slot range before component selection.
    pub fn clear_slots(&self, root_slot: &mut [i64], start: i64, count: i64, run_count: i64, deadline: f64) -> bool {
assert!(!self.closed, "Data Matrix numerical backend is closed");
assert!(run_count >= 0 && run_count <= 65536 && start >= 0 && start <= run_count && count >= 0 && count <= 256 && count <= run_count - start, "invalid Data Matrix numerical extent");
assert!(root_slot.len() >= (run_count) as usize, "short Data Matrix numerical buffers");



        if self.closed {
            panic!("{}", "Data Matrix numerical backend is closed".to_string());
        }
        if (run_count < 0_i64) || (run_count > 65536_i64) || (start < 0_i64) || (count < 0_i64) || (count > 256_i64) || ((start + count) > run_count) {
            panic!("{}", "invalid Data Matrix slot span".to_string());
        }
        if deadline != deadline {
            panic!("{}", "invalid Data Matrix source deadline".to_string());
        }
        if perf_counter() >= deadline {
            return false;
        }
        let _i: i64 = 0_i64;
        for i in start..(start + count) {
            { let __barry_value = -1_i64; let __barry_index = crate::numeric::checked_scratch_index(i); root_slot[__barry_index] = __barry_value; };
        }
        return perf_counter() < deadline;
    }

    /// Initialize per-component row extrema with empty-row sentinels before aggregating runs.
    pub fn prepare_rows(&self, row_left: &mut [i64], row_right: &mut [i64], slot: i64, height: i64, width: i64, deadline: f64) -> bool {
assert!(!self.closed, "Data Matrix numerical backend is closed");
assert!(slot >= 0 && slot <= 127 && height >= 1 && height <= 640 && width >= 1 && width <= 640, "invalid Data Matrix numerical extent");
assert!(row_left.len() >= (81920) as usize && row_right.len() >= (81920) as usize, "short Data Matrix numerical buffers");





        if self.closed {
            panic!("{}", "Data Matrix numerical backend is closed".to_string());
        }
        if (slot < 0_i64) || (slot > 127_i64) || (height < 1_i64) || (height > 640_i64) || (width < 1_i64) || (width > 640_i64) {
            panic!("{}", "invalid Data Matrix row layout".to_string());
        }
        if deadline != deadline {
            panic!("{}", "invalid Data Matrix source deadline".to_string());
        }
        if perf_counter() >= deadline {
            return false;
        }
        let _y: i64 = 0_i64;
        for y in 0_i64..height {
            if (({ let __barry_left: i64 = y; let __barry_right: i64 = 128_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return false;
            }
            { let __barry_value = width; let __barry_index = crate::numeric::checked_scratch_index((slot * 640_i64) + y); row_left[__barry_index] = __barry_value; };
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index((slot * 640_i64) + y); row_right[__barry_index] = __barry_value; };
        }
        return perf_counter() < deadline;
    }

    /// Accumulate selected component run extents by row using root-slot ownership; preserve untouched rows as empty.
    pub fn aggregate_rows(&self, parent: &[i64], root_slot: &[i64], run_y: &[i64], run_left: &[i64], run_right: &[i64], start: i64, count: i64, run_count: i64, height: i64, width: i64, row_left: &mut [i64], row_right: &mut [i64], deadline: f64) -> bool {
assert!(!self.closed, "Data Matrix numerical backend is closed");
assert!(run_count >= 0 && run_count <= 65536 && start >= 0 && start <= run_count && count >= 0 && count <= 256 && count <= run_count - start && height >= 1 && height <= 640 && width >= 1 && width <= 640, "invalid Data Matrix numerical extent");
assert!(parent.len() >= (run_count) as usize && root_slot.len() >= (run_count) as usize && run_y.len() >= (run_count) as usize && run_left.len() >= (run_count) as usize && run_right.len() >= (run_count) as usize && row_left.len() >= (81920) as usize && row_right.len() >= (81920) as usize, "short Data Matrix numerical buffers");















        if self.closed {
            panic!("{}", "Data Matrix numerical backend is closed".to_string());
        }
        if (run_count < 0_i64) || (run_count > 65536_i64) || (start < 0_i64) || (count < 0_i64) || (count > 256_i64) || ((start + count) > run_count) || (height < 1_i64) || (height > 640_i64) || (width < 1_i64) || (width > 640_i64) {
            panic!("{}", "invalid Data Matrix aggregate span".to_string());
        }
        if deadline != deadline {
            panic!("{}", "invalid Data Matrix source deadline".to_string());
        }
        if perf_counter() >= deadline {
            return false;
        }
        let _i: i64 = 0_i64;
        for i in start..(start + count) {
            let root: i64 = parent[crate::numeric::checked_scratch_index(i)];
            if (root < 0_i64) || (root >= run_count) {
                panic!("{}", "invalid Data Matrix final root".to_string());
            }
            if (parent[crate::numeric::checked_scratch_index(root)] != root) || (root_slot[crate::numeric::checked_scratch_index(root)] < (-1_i64)) || (root_slot[crate::numeric::checked_scratch_index(root)] > 127_i64) {
                panic!("{}", "invalid Data Matrix final root slot".to_string());
            }
            if (run_y[crate::numeric::checked_scratch_index(i)] < 0_i64) || (run_y[crate::numeric::checked_scratch_index(i)] >= height) || (run_left[crate::numeric::checked_scratch_index(i)] < 0_i64) || (run_left[crate::numeric::checked_scratch_index(i)] >= run_right[crate::numeric::checked_scratch_index(i)]) || (run_right[crate::numeric::checked_scratch_index(i)] > width) {
                panic!("{}", "invalid Data Matrix run extent".to_string());
            }
        }
        for i in start..(start + count) {
            let slot: i64 = root_slot[crate::numeric::checked_scratch_index(parent[crate::numeric::checked_scratch_index(i)])];
            if slot >= 0_i64 {
                let offset: i64 = (slot * 640_i64) + run_y[crate::numeric::checked_scratch_index(i)];
                let minimum: i64 = minimum(row_left[crate::numeric::checked_scratch_index(offset)], run_left[crate::numeric::checked_scratch_index(i)]);
                { let __barry_value = minimum; let __barry_index = crate::numeric::checked_scratch_index(offset); row_left[__barry_index] = __barry_value; };
                let maximum: i64 = maximum(row_right[crate::numeric::checked_scratch_index(offset)], run_right[crate::numeric::checked_scratch_index(i)]);
                { let __barry_value = maximum; let __barry_index = crate::numeric::checked_scratch_index(offset); row_right[__barry_index] = __barry_value; };
            }
        }
        return perf_counter() < deadline;
    }

    /// Measure fragmented component support along a proposed image-space edge using cached row extents and geometric tolerance.
    pub fn fragment_support(&self, row_left: &[i64], row_right: &[i64], cache: &mut [i64], slot: i64, source_width: i64, source_height: i64, width: i64, height: i64, x: f64, y: f64, dx: f64, dy: f64, length: f64, tolerance: f64, out: &mut [f64], deadline: f64) -> bool {
assert!(!self.closed, "Data Matrix numerical backend is closed");
assert!(slot >= 0 && slot < 128 && source_width >= 1 && source_width <= 640 && source_height >= 1 && source_height <= 640 && width >= 1 && height >= 1, "invalid Data Matrix numerical extent");
assert!(row_left.len() >= (81920) as usize && row_right.len() >= (81920) as usize && cache.len() >= (642) as usize && out.len() >= (2) as usize, "short Data Matrix numerical buffers");









        if self.closed {
            panic!("{}", "Data Matrix numerical backend is closed".to_string());
        }
        if (slot < 0_i64) || (slot >= 128_i64) || (source_width < 1_i64) || (source_width > 640_i64) || (source_height < 1_i64) || (source_height > 640_i64) || (width < 1_i64) || (height < 1_i64) {
            panic!("{}", "invalid Data Matrix fragment dimensions".to_string());
        }
        if (!f64_isfinite(x)) || (!f64_isfinite(y)) || (!f64_isfinite(dx)) || (!f64_isfinite(dy)) || ((dx == 0.0_f64) && (dy == 0.0_f64)) || (!f64_isfinite(length)) || (length <= 0.0_f64) || (!f64_isfinite(tolerance)) || (tolerance <= 0.0_f64) {
            panic!("{}", "invalid Data Matrix fragment geometry".to_string());
        }
        if deadline != deadline {
            panic!("{}", "invalid Data Matrix source deadline".to_string());
        }
        { let __barry_value = 1e+300_f64; let __barry_index = crate::numeric::checked_scratch_index(0_i64); out[__barry_index] = __barry_value; };
        { let __barry_value = -1e+300_f64; let __barry_index = crate::numeric::checked_scratch_index(1_i64); out[__barry_index] = __barry_value; };
        if perf_counter() >= deadline {
            return false;
        }
        let ready: i64 = to_i64(&(cache[crate::numeric::checked_scratch_index(512_i64 + slot)]));
        if (ready != 0_i64) && (ready != 1_i64) {
            panic!("{}", "invalid Data Matrix fragment cache flag".to_string());
        }
        let base: i64 = slot * 640_i64;
        let bounds: i64 = slot * 4_i64;
        let mut left: i64 = 0_i64;
        let mut right: i64 = 0_i64;
        let _row: i64 = 0_i64;
        if ready == 0_i64 {
            let mut low_x: i64 = source_width;
            let mut high_x: i64 = 0_i64;
            let mut low_y: i64 = source_height;
            let mut high_y: i64 = 0_i64;
            for row in 0_i64..source_height {
                if (({ let __barry_left: i64 = row; let __barry_right: i64 = 32_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                    return false;
                }
                left = to_i64(&(row_left[crate::numeric::checked_scratch_index(base + row)]));
                right = to_i64(&(row_right[crate::numeric::checked_scratch_index(base + row)]));
                if (left == source_width) && (right == 0_i64) {
                    continue;
                }
                if (left < 0_i64) || (left >= right) || (right > source_width) {
                    panic!("{}", "invalid Data Matrix fragment row".to_string());
                }
                low_x = minimum(low_x, left);
                high_x = maximum(high_x, right);
                low_y = minimum(low_y, row);
                high_y = maximum(high_y, row + 1_i64);
            }
            if high_x == 0_i64 {
                low_x = 0_i64;
                low_y = 0_i64;
            }
            { let __barry_value = low_x; let __barry_index = crate::numeric::checked_scratch_index(bounds); cache[__barry_index] = __barry_value; };
            { let __barry_value = high_x; let __barry_index = crate::numeric::checked_scratch_index(bounds + 1_i64); cache[__barry_index] = __barry_value; };
            { let __barry_value = low_y; let __barry_index = crate::numeric::checked_scratch_index(bounds + 2_i64); cache[__barry_index] = __barry_value; };
            { let __barry_value = high_y; let __barry_index = crate::numeric::checked_scratch_index(bounds + 3_i64); cache[__barry_index] = __barry_value; };
            { let __barry_value = 1_i64; let __barry_index = crate::numeric::checked_scratch_index(512_i64 + slot); cache[__barry_index] = __barry_value; };
        }
        let xmin: i64 = to_i64(&(cache[crate::numeric::checked_scratch_index(bounds)]));
        let xmax: i64 = to_i64(&(cache[crate::numeric::checked_scratch_index(bounds + 1_i64)]));
        let ymin: i64 = to_i64(&(cache[crate::numeric::checked_scratch_index(bounds + 2_i64)]));
        let ymax: i64 = to_i64(&(cache[crate::numeric::checked_scratch_index(bounds + 3_i64)]));
        if (xmin < 0_i64) || (xmin > xmax) || (xmax > source_width) || (ymin < 0_i64) || (ymin > ymax) || (ymax > source_height) {
            panic!("{}", "invalid Data Matrix fragment cache bounds".to_string());
        }
        if (xmin == xmax) || (ymin == ymax) {
            return perf_counter() < deadline;
        }
        let sx: f64 = (to_f64(&(width)) as f64) / (to_f64(&(source_width)) as f64);
        let sy: f64 = (to_f64(&(height)) as f64) / (to_f64(&(source_height)) as f64);
        let mut normal_min: f64 = 1e+300_f64;
        let mut normal_max: f64 = -1e+300_f64;
        let mut forward: f64 = -1e+300_f64;
        let _corner: i64 = 0_i64;
        let mut along: f64;
        let mut normal: f64;
        let mut px: f64;
        let mut py: f64;
        for corner in 0_i64..4_i64 {
            px = (to_f64(&((if ({ let __barry_left: i64 = corner; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64 { xmin } else { xmax }))) * sx) - x;
            py = (to_f64(&((if corner < 2_i64 { ymin } else { ymax }))) * sy) - y;
            normal = (dy * px) - (dx * py);
            along = (dx * px) + (dy * py);
            if (!f64_isfinite(normal)) || (!f64_isfinite(along)) {
                return false;
            }
            normal_min = minimum(normal_min, normal);
            normal_max = maximum(normal_max, normal);
            forward = maximum(forward, along);
        }
        if (normal_min > tolerance) || (normal_max < (-tolerance)) || (forward <= (length + tolerance)) {
            return perf_counter() < deadline;
        }
        let mut first: f64 = 1e+300_f64;
        let mut last: f64 = -1e+300_f64;
        let _phase: i64 = 0_i64;
        let _side: i64 = 0_i64;
        for row in ymin..ymax {
            if (({ let __barry_left: i64 = row; let __barry_right: i64 = 32_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return false;
            }
            left = to_i64(&(row_left[crate::numeric::checked_scratch_index(base + row)]));
            right = to_i64(&(row_right[crate::numeric::checked_scratch_index(base + row)]));
            if left >= right {
                continue;
            }
            for phase in 0_i64..2_i64 {
                py = (to_f64(&((row + phase))) * sy) - y;
                for side in 0_i64..2_i64 {
                    px = (to_f64(&((if side == 0_i64 { left } else { right }))) * sx) - x;
                    normal = (dy * px) - (dx * py);
                    if (normal).abs() <= tolerance {
                        along = (dx * px) + (dy * py);
                        first = minimum(first, along);
                        last = maximum(last, along);
                    }
                }
            }
        }
        { let __barry_value = first; let __barry_index = crate::numeric::checked_scratch_index(0_i64); out[__barry_index] = __barry_value; };
        { let __barry_value = last; let __barry_index = crate::numeric::checked_scratch_index(1_i64); out[__barry_index] = __barry_value; };
        return perf_counter() < deadline;
    }

    /// Permanently close this backend; frontend/decoder output is reset where applicable. Further processing is invalid.
    pub fn close(&mut self) {
        { let __barry_value = true; self.closed = __barry_value; };
    }
}
