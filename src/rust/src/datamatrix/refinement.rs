// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Refine an ECC200 homography from observed module-edge transitions.
//! Known sampled bits select edge constraints, but do not establish payload validity.
//! Reusable design/normal-equation buffers fit eight projective coefficients with
//! the ninth fixed to one. Pixel observations are mapped from normalized 0..144
//! symbol coordinates; finite, nondegenerate geometry and deadline checks reject
//! unusable fits. The caller resamples and independently decodes any accepted fit.
// One-time import of authenticated adapted Rust; recognition arithmetic preserved.
use crate::algorithm::*;

/// Reusable bounded workspace for homography refinement from module-edge observations.
#[derive(Debug)]
pub struct DataMatrixGridRefiner {
    /// Selected module-transition identifiers. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub edges: crate::buffers::I64Buffer,
    /// Interleaved x/y sampling points. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub points: crate::buffers::F64Buffer,
    /// Sampled gray-level observations. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub values: crate::buffers::F64Buffer,
    /// Per-sample validity flags. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub valid: crate::buffers::I64Buffer,
    /// Eight-column projective fitting design rows. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub design: crate::buffers::F64Buffer,
    /// Projective fit target observations. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub targets: crate::buffers::F64Buffer,
    /// Constraint axis identifiers. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub axes: crate::buffers::I64Buffer,
    /// Selected observation/component indices or flags. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub selected: crate::buffers::I64Buffer,
    /// Per-observation fit residuals. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub errors: crate::buffers::F64Buffer,
    /// Observation residual ranking scratch. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub ranks: crate::buffers::F64Buffer,
    /// Eight-by-nine augmented normal equations. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub normal: crate::buffers::F64Buffer,
    /// Normal-equation diagonal scaling factors. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub scales: crate::buffers::F64Buffer,
    /// Eight solved projective coefficients. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub coefficients: crate::buffers::F64Buffer,
    /// Candidate nine-coefficient projective mapping. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub candidate: crate::buffers::F64Buffer,
}

impl DataMatrixGridRefiner {
    /// Construct the reusable workspace and initialize empty output/progress state; allocation occurs here rather than per hypothesis.
    pub fn new() -> Self {
        let mut __field_edges: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_points: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_values: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_valid: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_design: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_targets: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_axes: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_selected: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_errors: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_ranks: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_normal: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_scales: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_coefficients: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_candidate: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        '__ctor_18: {
            __field_edges = crate::buffers::filled_i64(0_i64, usize::try_from(128_i64).expect("negative capacity"));
            __field_points = crate::buffers::filled_f64(0.0_f64, usize::try_from(2304_i64).expect("negative capacity"));
            __field_values = crate::buffers::filled_f64(0.0_f64, usize::try_from(1152_i64).expect("negative capacity"));
            __field_valid = crate::buffers::filled_i64(0_i64, usize::try_from(1152_i64).expect("negative capacity"));
            __field_design = crate::buffers::filled_f64(0.0_f64, usize::try_from(1024_i64).expect("negative capacity"));
            __field_targets = crate::buffers::filled_f64(0.0_f64, usize::try_from(128_i64).expect("negative capacity"));
            __field_axes = crate::buffers::filled_i64(0_i64, usize::try_from(128_i64).expect("negative capacity"));
            __field_selected = crate::buffers::filled_i64(0_i64, usize::try_from(128_i64).expect("negative capacity"));
            __field_errors = crate::buffers::filled_f64(0.0_f64, usize::try_from(128_i64).expect("negative capacity"));
            __field_ranks = crate::buffers::filled_f64(0.0_f64, usize::try_from(128_i64).expect("negative capacity"));
            __field_normal = crate::buffers::filled_f64(0.0_f64, usize::try_from(72_i64).expect("negative capacity"));
            __field_scales = crate::buffers::filled_f64(0.0_f64, usize::try_from(8_i64).expect("negative capacity"));
            __field_coefficients = crate::buffers::filled_f64(0.0_f64, usize::try_from(8_i64).expect("negative capacity"));
            __field_candidate = crate::buffers::filled_f64(0.0_f64, usize::try_from(9_i64).expect("negative capacity"));
        }
        DataMatrixGridRefiner {
            edges: __field_edges,
            points: __field_points,
            values: __field_values,
            valid: __field_valid,
            design: __field_design,
            targets: __field_targets,
            axes: __field_axes,
            selected: __field_selected,
            errors: __field_errors,
            ranks: __field_ranks,
            normal: __field_normal,
            scales: __field_scales,
            coefficients: __field_coefficients,
            candidate: __field_candidate,
        }
    }

    /// Accumulate selected eight-coefficient normal equations, scale diagonals and pivot the solve; false rejects singular/nonfinite or expired work.
    pub fn _solve(&mut self, count: i64, deadline: f64) -> bool {
        let mut i: i64 = 0_i64;
        let _j: i64 = 0_i64;
        let _k: i64 = 0_i64;
        let mut p: i64 = 0_i64;
        let _q: i64 = 0_i64;
        for i in 0_i64..72_i64 {
            { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(i); self.normal[__barry_index] = __barry_value; };
        }
        let mut value: f64;
        for p in 0_i64..count {
            if perf_counter() >= deadline {
                return false;
            }
            if to_i64(&(to_i64(&(self.selected[crate::numeric::checked_scratch_index(p)])))) == 0_i64 {
                continue;
            }
            for i in 0_i64..8_i64 {
                value = to_f64(&(to_f64(&(self.design[crate::numeric::checked_scratch_index((p * 8_i64) + i)]))));
                { let __barry_value = to_f64(&(to_f64(&(self.normal[crate::numeric::checked_scratch_index((i * 9_i64) + 8_i64)])))) + (value * to_f64(&(to_f64(&(self.targets[crate::numeric::checked_scratch_index(p)]))))); let __barry_index = crate::numeric::checked_scratch_index((i * 9_i64) + 8_i64); self.normal[__barry_index] = __barry_value; };
                for j in 0_i64..8_i64 {
                    { let __barry_value = to_f64(&(to_f64(&(self.normal[crate::numeric::checked_scratch_index((i * 9_i64) + j)])))) + (value * to_f64(&(to_f64(&(self.design[crate::numeric::checked_scratch_index((p * 8_i64) + j)]))))); let __barry_index = crate::numeric::checked_scratch_index((i * 9_i64) + j); self.normal[__barry_index] = __barry_value; };
                }
            }
        }
        for i in 0_i64..8_i64 {
            let diagonal: f64 = to_f64(&(to_f64(&(self.normal[crate::numeric::checked_scratch_index((i * 9_i64) + i)]))));
            if (!f64_isfinite(diagonal)) || (diagonal <= 1e-20_f64) {
                return false;
            }
            { let __barry_value = to_f64(&(sqrt(diagonal))); let __barry_index = crate::numeric::checked_scratch_index(i); self.scales[__barry_index] = __barry_value; };
        }
        for i in 0_i64..8_i64 {
            for j in 0_i64..8_i64 {
                { let __barry_value = (to_f64(&(to_f64(&(self.normal[crate::numeric::checked_scratch_index((i * 9_i64) + j)])))) as f64) / ((to_f64(&(to_f64(&(self.scales[crate::numeric::checked_scratch_index(i)])))) * to_f64(&(to_f64(&(self.scales[crate::numeric::checked_scratch_index(j)]))))) as f64); let __barry_index = crate::numeric::checked_scratch_index((i * 9_i64) + j); self.normal[__barry_index] = __barry_value; };
            }
            { let __barry_value = (to_f64(&(to_f64(&(self.normal[crate::numeric::checked_scratch_index((i * 9_i64) + 8_i64)])))) as f64) / (to_f64(&(to_f64(&(self.scales[crate::numeric::checked_scratch_index(i)])))) as f64); let __barry_index = crate::numeric::checked_scratch_index((i * 9_i64) + 8_i64); self.normal[__barry_index] = __barry_value; };
        }
        let mut largest: f64 = 0.0_f64;
        let mut smallest: f64 = 1e+100_f64;
        for k in 0_i64..8_i64 {
            if perf_counter() >= deadline {
                return false;
            }
            p = k;
            let mut pivot: f64 = to_f64(&((to_f64(&(to_f64(&(self.normal[crate::numeric::checked_scratch_index((k * 9_i64) + k)]))))).abs()));
            for i in (k + 1_i64)..8_i64 {
                value = (to_f64(&(to_f64(&(self.normal[crate::numeric::checked_scratch_index((i * 9_i64) + k)]))))).abs();
                if value > pivot {
                    pivot = value;
                    p = i;
                }
            }
            if (!f64_isfinite(pivot)) || (pivot <= 1e-10_f64) {
                return false;
            }
            largest = maximum(largest, pivot);
            smallest = minimum(smallest, pivot);
            if smallest <= (largest * 1e-10_f64) {
                return false;
            }
            if p != k {
                for j in k..9_i64 {
                    value = to_f64(&(to_f64(&(self.normal[crate::numeric::checked_scratch_index((k * 9_i64) + j)]))));
                    { let __barry_value = to_f64(&(self.normal[crate::numeric::checked_scratch_index((p * 9_i64) + j)])); let __barry_index = crate::numeric::checked_scratch_index((k * 9_i64) + j); self.normal[__barry_index] = __barry_value; };
                    { let __barry_value = value; let __barry_index = crate::numeric::checked_scratch_index((p * 9_i64) + j); self.normal[__barry_index] = __barry_value; };
                }
            }
            for i in (k + 1_i64)..8_i64 {
                let factor: f64 = (to_f64(&(to_f64(&(self.normal[crate::numeric::checked_scratch_index((i * 9_i64) + k)])))) as f64) / (to_f64(&(to_f64(&(self.normal[crate::numeric::checked_scratch_index((k * 9_i64) + k)])))) as f64);
                { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index((i * 9_i64) + k); self.normal[__barry_index] = __barry_value; };
                for j in (k + 1_i64)..9_i64 {
                    { let __barry_value = to_f64(&(to_f64(&(self.normal[crate::numeric::checked_scratch_index((i * 9_i64) + j)])))) - (factor * to_f64(&(to_f64(&(self.normal[crate::numeric::checked_scratch_index((k * 9_i64) + j)]))))); let __barry_index = crate::numeric::checked_scratch_index((i * 9_i64) + j); self.normal[__barry_index] = __barry_value; };
                }
            }
        }
        for q in 0_i64..8_i64 {
            if perf_counter() >= deadline {
                return false;
            }
            i = 7_i64 - q;
            value = to_f64(&(to_f64(&(self.normal[crate::numeric::checked_scratch_index((i * 9_i64) + 8_i64)]))));
            for j in (i + 1_i64)..8_i64 {
                value -= to_f64(&(to_f64(&(self.normal[crate::numeric::checked_scratch_index((i * 9_i64) + j)])))) * to_f64(&(to_f64(&(self.coefficients[crate::numeric::checked_scratch_index(j)]))));
            }
            value /= to_f64(&(to_f64(&(self.normal[crate::numeric::checked_scratch_index((i * 9_i64) + i)]))));
            if !f64_isfinite(value) {
                return false;
            }
            { let __barry_value = value; let __barry_index = crate::numeric::checked_scratch_index(i); self.coefficients[__barry_index] = __barry_value; };
        }
        for i in 0_i64..8_i64 {
            { let __barry_value = (to_f64(&(to_f64(&(self.coefficients[crate::numeric::checked_scratch_index(i)])))) as f64) / (to_f64(&(to_f64(&(self.scales[crate::numeric::checked_scratch_index(i)])))) as f64); let __barry_index = crate::numeric::checked_scratch_index(i); self.coefficients[__barry_index] = __barry_value; };
            if !f64_isfinite(to_f64(&(to_f64(&(self.coefficients[crate::numeric::checked_scratch_index(i)]))))) {
                return false;
            }
        }
        return perf_counter() < deadline;
    }

    /// Fit a candidate homography from observed transitions using borrowed image/matrix inputs. Image stride is bytes with no final-row padding requirement; out requires nine coefficients. False leaves scratch/output uncommitted; invalid buffer/image spans panic.
    pub(crate) fn refine(&mut self, numerics: &mut QRNumerics, source_numerics: &DmNumerics, pixels: BarryGray, width: i64, height: i64, stride: i64, matrix: &[i64], rows: i64, columns: i64, polarity: i64, homography: &[f64], out: &mut [f64], deadline: f64) -> bool {
assert!(homography.len() >= 9 && out.len() >= 9, "short Data Matrix refinement buffers");

        if perf_counter() >= deadline {
            return false;
        }
        if dm_size_index(rows, columns) < 0_i64 {
            return false;
        }
        if ((matrix.len() as i64) < (rows * columns)) || ((homography.len() as i64) < 9_i64) || ((out.len() as i64) < 9_i64) {
            panic!("{}", "invalid Data Matrix refinement buffer span".to_string());
        }
        if (width < 1_i64) || (height < 1_i64) || (width > 65535_i64) || (height > 65535_i64) || ((width * height) > 100000000_i64) || (stride < width) {
            panic!("{}", "invalid grayscale image span".to_string());
        }
        if (pixels.len() as i64) < width {
            panic!("{}", "invalid grayscale image span".to_string());
        }
        if (height > 1_i64) && (stride > ({ let __barry_left: i64 = pixels.len() as i64 - width; let __barry_right: i64 = height - 1_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } })) {
            panic!("{}", "invalid grayscale image span".to_string());
        }
        if (polarity != 0_i64) && (polarity != 1_i64) {
            return false;
        }
        let _i: i64 = 0_i64;
        let _j: i64 = 0_i64;
        let mut k: i64 = 0_i64;
        for i in 0_i64..9_i64 {
            if !f64_isfinite(to_f64(&(homography[crate::numeric::checked_scratch_index(i)]))) {
                return false;
            }
        }
        if to_f64(&(homography[crate::numeric::checked_scratch_index(8_i64)])) != 1.0_f64 {
            return false;
        }
        let determinant: f64 = ((to_f64(&(homography[crate::numeric::checked_scratch_index(0_i64)])) * (to_f64(&(homography[crate::numeric::checked_scratch_index(4_i64)])) - (to_f64(&(homography[crate::numeric::checked_scratch_index(5_i64)])) * to_f64(&(homography[crate::numeric::checked_scratch_index(7_i64)]))))) - (to_f64(&(homography[crate::numeric::checked_scratch_index(1_i64)])) * (to_f64(&(homography[crate::numeric::checked_scratch_index(3_i64)])) - (to_f64(&(homography[crate::numeric::checked_scratch_index(5_i64)])) * to_f64(&(homography[crate::numeric::checked_scratch_index(6_i64)])))))) + (to_f64(&(homography[crate::numeric::checked_scratch_index(2_i64)])) * ((to_f64(&(homography[crate::numeric::checked_scratch_index(3_i64)])) * to_f64(&(homography[crate::numeric::checked_scratch_index(7_i64)]))) - (to_f64(&(homography[crate::numeric::checked_scratch_index(4_i64)])) * to_f64(&(homography[crate::numeric::checked_scratch_index(6_i64)])))));
        if (!f64_isfinite(determinant)) || (determinant == 0.0_f64) {
            return false;
        }
        let mut input_denominator: f64;
        let mut input_u: f64;
        let mut input_v: f64;
        for i in 0_i64..4_i64 {
            input_u = if (i == 1_i64) || (i == 2_i64) { 144.0_f64 } else { 0.0_f64 };
            input_v = if i >= 2_i64 { 144.0_f64 } else { 0.0_f64 };
            input_denominator = ((to_f64(&(homography[crate::numeric::checked_scratch_index(6_i64)])) * input_u) + (to_f64(&(homography[crate::numeric::checked_scratch_index(7_i64)])) * input_v)) + 1.0_f64;
            if (!f64_isfinite(input_denominator)) || (input_denominator <= 0.0_f64) {
                return false;
            }
        }
        let count: i64 = { let __barry_arg_1 = rows; let __barry_arg_2 = columns; let __barry_arg_4 = deadline; source_numerics.grid_edges(&*matrix, __barry_arg_1, __barry_arg_2, &mut self.edges, __barry_arg_4) };
        if (count < 24_i64) || (count > 128_i64) {
            return false;
        }
        let mut axis: i64;
        let mut cell: i64;
        let mut column: i64;
        let mut identifier: i64;
        let mut row: i64;
        let mut u: f64;
        let mut v: f64;
        let mut x: f64;
        let mut y: f64;
        for i in 0_i64..count {
            if perf_counter() >= deadline {
                return false;
            }
            identifier = to_i64(&(to_i64(&(self.edges[crate::numeric::checked_scratch_index(i)]))));
            axis = { let __barry_left: i64 = identifier; let __barry_right: i64 = 20736_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
            cell = { let __barry_left: i64 = identifier; let __barry_right: i64 = 20736_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            row = { let __barry_left: i64 = cell; let __barry_right: i64 = columns; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
            column = { let __barry_left: i64 = cell; let __barry_right: i64 = columns; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            if (identifier < 0_i64) || (axis > 1_i64) || (row >= rows) {
                return false;
            }
            if ((axis == 0_i64) && ((column + 1_i64) >= columns)) || ((axis == 1_i64) && ((row + 1_i64) >= rows)) {
                return false;
            }
            u = ((to_f64(&(column)) + 1.0_f64) as f64) / (to_f64(&(columns)) as f64);
            v = ((to_f64(&(row)) + 0.5_f64) as f64) / (to_f64(&(rows)) as f64);
            if axis == 1_i64 {
                u = ((to_f64(&(column)) + 0.5_f64) as f64) / (to_f64(&(columns)) as f64);
                v = ((to_f64(&(row)) + 1.0_f64) as f64) / (to_f64(&(rows)) as f64);
            }
            for j in 0_i64..9_i64 {
                let offset: f64 = (-0.6_f64) + (0.15_f64 * to_f64(&(j)));
                x = u;
                y = v;
                if axis == 0_i64 {
                    x += (offset as f64) / (to_f64(&(columns)) as f64);
                } else {
                    y += (offset as f64) / (to_f64(&(rows)) as f64);
                }
                { let __barry_value = x * 144.0_f64; let __barry_index = crate::numeric::checked_scratch_index(((i * 9_i64) + j) * 2_i64); self.points[__barry_index] = __barry_value; };
                { let __barry_value = y * 144.0_f64; let __barry_index = crate::numeric::checked_scratch_index((((i * 9_i64) + j) * 2_i64) + 1_i64); self.points[__barry_index] = __barry_value; };
            }
        }
        if !{ let __barry_arg_2 = count * 9_i64; let __barry_arg_3 = deadline; numerics.project_points(&*homography, &mut self.points, __barry_arg_2, __barry_arg_3) } {
            return false;
        }
        if !{ let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = count * 9_i64; let __barry_arg_8 = deadline; numerics.sample_points(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &self.points, __barry_arg_5, &mut self.values, &mut self.valid, __barry_arg_8) } {
            return false;
        }
        let mut accepted: i64 = 0_i64;
        let mut vertical: i64 = 0_i64;
        let mut horizontal: i64 = 0_i64;
        let mut scale: f64;
        for i in 0_i64..count {
            if perf_counter() >= deadline {
                return false;
            }
            let mut observed: bool = true;
            for j in 0_i64..9_i64 {
                if (to_i64(&(to_i64(&(self.valid[crate::numeric::checked_scratch_index((i * 9_i64) + j)])))) == 0_i64) || (!f64_isfinite(to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index((i * 9_i64) + j)])))))) {
                    observed = false;
                }
            }
            if !observed {
                continue;
            }
            identifier = to_i64(&(to_i64(&(self.edges[crate::numeric::checked_scratch_index(i)]))));
            axis = { let __barry_left: i64 = identifier; let __barry_right: i64 = 20736_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
            cell = { let __barry_left: i64 = identifier; let __barry_right: i64 = 20736_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            row = { let __barry_left: i64 = cell; let __barry_right: i64 = columns; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
            column = { let __barry_left: i64 = cell; let __barry_right: i64 = columns; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            let first_bit: i64 = to_i64(&(matrix[crate::numeric::checked_scratch_index(cell)]));
            let second_cell: i64 = if axis == 0_i64 { cell + 1_i64 } else { cell + columns };
            let second_bit: i64 = to_i64(&(matrix[crate::numeric::checked_scratch_index(second_cell)]));
            if ((first_bit != 0_i64) && (first_bit != 1_i64)) || (second_bit != (1_i64 - first_bit)) {
                continue;
            }
            let mut direction: f64 = if first_bit == 1_i64 { 1.0_f64 } else { -1.0_f64 };
            if polarity == 1_i64 {
                direction = -direction;
            }
            let first: f64 = (to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(i * 9_i64)])))) + to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index((i * 9_i64) + 1_i64)]))))) * 0.5_f64;
            let last: f64 = (to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index((i * 9_i64) + 7_i64)])))) + to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index((i * 9_i64) + 8_i64)]))))) * 0.5_f64;
            if (direction * (last - first)) < 24.0_f64 {
                continue;
            }
            let midpoint: f64 = (first + last) * 0.5_f64;
            let mut crossings: i64 = 0_i64;
            let mut delta: f64 = 0.0_f64;
            for j in 0_i64..8_i64 {
                let left: f64 = (to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index((i * 9_i64) + j)])))) - midpoint) * direction;
                let right: f64 = (to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(((i * 9_i64) + j) + 1_i64)])))) - midpoint) * direction;
                if (left <= 0.0_f64) && (right > 0.0_f64) {
                    crossings += 1_i64;
                    delta = ((-0.6_f64) + (0.15_f64 * to_f64(&(j)))) + (((0.15_f64 * (-left)) as f64) / ((right - left) as f64));
                }
            }
            if (crossings != 1_i64) || (!f64_isfinite(delta)) || ((delta).abs() > 0.48_f64) {
                continue;
            }
            u = ((to_f64(&(column)) + 1.0_f64) as f64) / (to_f64(&(columns)) as f64);
            v = ((to_f64(&(row)) + 0.5_f64) as f64) / (to_f64(&(rows)) as f64);
            scale = to_f64(&(columns));
            if axis == 1_i64 {
                u = ((to_f64(&(column)) + 0.5_f64) as f64) / (to_f64(&(columns)) as f64);
                v = ((to_f64(&(row)) + 1.0_f64) as f64) / (to_f64(&(rows)) as f64);
                scale = to_f64(&(rows));
            }
            for j in 0_i64..8_i64 {
                { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index((accepted * 8_i64) + j); self.design[__barry_index] = __barry_value; };
            }
            if axis == 0_i64 {
                { let __barry_value = scale; let __barry_index = crate::numeric::checked_scratch_index(accepted * 8_i64); self.design[__barry_index] = __barry_value; };
                { let __barry_value = u * scale; let __barry_index = crate::numeric::checked_scratch_index((accepted * 8_i64) + 1_i64); self.design[__barry_index] = __barry_value; };
                { let __barry_value = v * scale; let __barry_index = crate::numeric::checked_scratch_index((accepted * 8_i64) + 2_i64); self.design[__barry_index] = __barry_value; };
                { let __barry_value = ((-u) * u) * scale; let __barry_index = crate::numeric::checked_scratch_index((accepted * 8_i64) + 6_i64); self.design[__barry_index] = __barry_value; };
                { let __barry_value = ((-u) * v) * scale; let __barry_index = crate::numeric::checked_scratch_index((accepted * 8_i64) + 7_i64); self.design[__barry_index] = __barry_value; };
                vertical += 1_i64;
            } else {
                { let __barry_value = scale; let __barry_index = crate::numeric::checked_scratch_index((accepted * 8_i64) + 3_i64); self.design[__barry_index] = __barry_value; };
                { let __barry_value = u * scale; let __barry_index = crate::numeric::checked_scratch_index((accepted * 8_i64) + 4_i64); self.design[__barry_index] = __barry_value; };
                { let __barry_value = v * scale; let __barry_index = crate::numeric::checked_scratch_index((accepted * 8_i64) + 5_i64); self.design[__barry_index] = __barry_value; };
                { let __barry_value = ((-u) * v) * scale; let __barry_index = crate::numeric::checked_scratch_index((accepted * 8_i64) + 6_i64); self.design[__barry_index] = __barry_value; };
                { let __barry_value = ((-v) * v) * scale; let __barry_index = crate::numeric::checked_scratch_index((accepted * 8_i64) + 7_i64); self.design[__barry_index] = __barry_value; };
                horizontal += 1_i64;
            }
            { let __barry_value = delta; let __barry_index = crate::numeric::checked_scratch_index(accepted); self.targets[__barry_index] = __barry_value; };
            { let __barry_value = axis; let __barry_index = crate::numeric::checked_scratch_index(accepted); self.axes[__barry_index] = __barry_value; };
            { let __barry_value = 1_i64; let __barry_index = crate::numeric::checked_scratch_index(accepted); self.selected[__barry_index] = __barry_value; };
            accepted += 1_i64;
        }
        if (vertical < 12_i64) || (horizontal < 12_i64) {
            return false;
        }
        let _turn: i64 = 0_i64;
        for _turn in 0_i64..3_i64 {
            if !self._solve(accepted, deadline) {
                return false;
            }
            let mut ranked: i64 = 0_i64;
            for i in 0_i64..accepted {
                if perf_counter() >= deadline {
                    return false;
                }
                let mut predicted: f64 = 0.0_f64;
                for j in 0_i64..8_i64 {
                    predicted += to_f64(&(to_f64(&(self.design[crate::numeric::checked_scratch_index((i * 8_i64) + j)])))) * to_f64(&(to_f64(&(self.coefficients[crate::numeric::checked_scratch_index(j)]))));
                }
                let error: f64 = to_f64(&(((predicted - to_f64(&(to_f64(&(self.targets[crate::numeric::checked_scratch_index(i)])))))).abs()));
                if !f64_isfinite(error) {
                    return false;
                }
                { let __barry_value = error; let __barry_index = crate::numeric::checked_scratch_index(i); self.errors[__barry_index] = __barry_value; };
                if to_i64(&(to_i64(&(self.selected[crate::numeric::checked_scratch_index(i)])))) != 0_i64 {
                    k = ranked;
                    while (k > 0_i64) && (to_f64(&(to_f64(&(self.ranks[crate::numeric::checked_scratch_index(k - 1_i64)])))) > error) {
                        if (({ let __barry_left: i64 = k; let __barry_right: i64 = 16_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                            return false;
                        }
                        { let __barry_value = to_f64(&(self.ranks[crate::numeric::checked_scratch_index(k - 1_i64)])); let __barry_index = crate::numeric::checked_scratch_index(k); self.ranks[__barry_index] = __barry_value; };
                        k -= 1_i64;
                    }
                    { let __barry_value = error; let __barry_index = crate::numeric::checked_scratch_index(k); self.ranks[__barry_index] = __barry_value; };
                    ranked += 1_i64;
                }
            }
            if ranked < 24_i64 {
                return false;
            }
            let mut median: f64 = to_f64(&(to_f64(&(self.ranks[crate::numeric::checked_scratch_index({ let __barry_left: i64 = ranked; let __barry_right: i64 = 2_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } })]))));
            if ({ let __barry_left: i64 = ranked; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64 {
                median = (median + to_f64(&(to_f64(&(self.ranks[crate::numeric::checked_scratch_index(({ let __barry_left: i64 = ranked; let __barry_right: i64 = 2_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) - 1_i64)]))))) * 0.5_f64;
            }
            let cutoff: f64 = maximum(0.06_f64, 3.0_f64 * median);
            vertical = 0_i64;
            horizontal = 0_i64;
            for i in 0_i64..accepted {
                if perf_counter() >= deadline {
                    return false;
                }
                { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.selected[__barry_index] = __barry_value; };
                if to_f64(&(to_f64(&(self.errors[crate::numeric::checked_scratch_index(i)])))) <= cutoff {
                    { let __barry_value = 1_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.selected[__barry_index] = __barry_value; };
                    if to_i64(&(to_i64(&(self.axes[crate::numeric::checked_scratch_index(i)])))) == 0_i64 {
                        vertical += 1_i64;
                    } else {
                        horizontal += 1_i64;
                    }
                }
            }
            if (vertical < 12_i64) || (horizontal < 12_i64) {
                return false;
            }
        }
        let mut before: f64 = 0.0_f64;
        let mut after: f64 = 0.0_f64;
        for i in 0_i64..accepted {
            if perf_counter() >= deadline {
                return false;
            }
            if to_i64(&(to_i64(&(self.selected[crate::numeric::checked_scratch_index(i)])))) != 0_i64 {
                before += to_f64(&((to_f64(&(to_f64(&(self.targets[crate::numeric::checked_scratch_index(i)]))))).abs()));
                after += to_f64(&(to_f64(&(self.errors[crate::numeric::checked_scratch_index(i)]))));
            }
        }
        if (!f64_isfinite(before)) || (!f64_isfinite(after)) || (after >= before) {
            return false;
        }
        let a: f64 = to_f64(&(to_f64(&(self.coefficients[crate::numeric::checked_scratch_index(0_i64)]))));
        let b: f64 = to_f64(&(to_f64(&(self.coefficients[crate::numeric::checked_scratch_index(1_i64)]))));
        let c: f64 = to_f64(&(to_f64(&(self.coefficients[crate::numeric::checked_scratch_index(2_i64)]))));
        let d: f64 = to_f64(&(to_f64(&(self.coefficients[crate::numeric::checked_scratch_index(3_i64)]))));
        let e: f64 = to_f64(&(to_f64(&(self.coefficients[crate::numeric::checked_scratch_index(4_i64)]))));
        let f: f64 = to_f64(&(to_f64(&(self.coefficients[crate::numeric::checked_scratch_index(5_i64)]))));
        let g: f64 = to_f64(&(to_f64(&(self.coefficients[crate::numeric::checked_scratch_index(6_i64)]))));
        let h: f64 = to_f64(&(to_f64(&(self.coefficients[crate::numeric::checked_scratch_index(7_i64)]))));
        let mut denominator: f64;
        for i in 0_i64..4_i64 {
            if perf_counter() >= deadline {
                return false;
            }
            u = if (i == 1_i64) || (i == 2_i64) { 1.0_f64 } else { 0.0_f64 };
            v = if i >= 2_i64 { 1.0_f64 } else { 0.0_f64 };
            denominator = ((g * u) + (h * v)) + 1.0_f64;
            if (!f64_isfinite(denominator)) || (denominator <= 0.0_f64) {
                return false;
            }
            x = (((((1.0_f64 + b) * u) + (c * v)) + a) as f64) / (denominator as f64);
            y = ((((e * u) + ((1.0_f64 + f) * v)) + d) as f64) / (denominator as f64);
            if (!f64_isfinite(x)) || (!f64_isfinite(y)) {
                return false;
            }
            if ((((x - u)).abs() * to_f64(&(columns))) > 1.0_f64) || ((((y - v)).abs() * to_f64(&(rows))) > 1.0_f64) {
                return false;
            }
        }
        for i in 0_i64..3_i64 {
            if perf_counter() >= deadline {
                return false;
            }
            let hx: f64 = to_f64(&(homography[crate::numeric::checked_scratch_index(i * 3_i64)])) * 144.0_f64;
            let hy: f64 = to_f64(&(homography[crate::numeric::checked_scratch_index((i * 3_i64) + 1_i64)])) * 144.0_f64;
            let hz: f64 = to_f64(&(homography[crate::numeric::checked_scratch_index((i * 3_i64) + 2_i64)]));
            { let __barry_value = ((hx * (1.0_f64 + b)) + (hy * e)) + (hz * g); let __barry_index = crate::numeric::checked_scratch_index(i * 3_i64); self.candidate[__barry_index] = __barry_value; };
            { let __barry_value = ((hx * c) + (hy * (1.0_f64 + f))) + (hz * h); let __barry_index = crate::numeric::checked_scratch_index((i * 3_i64) + 1_i64); self.candidate[__barry_index] = __barry_value; };
            { let __barry_value = ((hx * a) + (hy * d)) + hz; let __barry_index = crate::numeric::checked_scratch_index((i * 3_i64) + 2_i64); self.candidate[__barry_index] = __barry_value; };
        }
        denominator = to_f64(&(to_f64(&(self.candidate[crate::numeric::checked_scratch_index(8_i64)]))));
        if (!f64_isfinite(denominator)) || ((denominator).abs() <= 1e-12_f64) {
            return false;
        }
        for i in 0_i64..9_i64 {
            scale = denominator;
            if ({ let __barry_left: i64 = i; let __barry_right: i64 = 3_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) != 2_i64 {
                scale *= 144.0_f64;
            }
            { let __barry_value = (to_f64(&(to_f64(&(self.candidate[crate::numeric::checked_scratch_index(i)])))) as f64) / (scale as f64); let __barry_index = crate::numeric::checked_scratch_index(i); self.candidate[__barry_index] = __barry_value; };
            if !f64_isfinite(to_f64(&(to_f64(&(self.candidate[crate::numeric::checked_scratch_index(i)]))))) {
                return false;
            }
        }
        { let __barry_value = 1.0_f64; let __barry_index = crate::numeric::checked_scratch_index(8_i64); self.candidate[__barry_index] = __barry_value; };
        for i in 0_i64..4_i64 {
            input_u = if (i == 1_i64) || (i == 2_i64) { 144.0_f64 } else { 0.0_f64 };
            input_v = if i >= 2_i64 { 144.0_f64 } else { 0.0_f64 };
            input_denominator = ((to_f64(&(to_f64(&(self.candidate[crate::numeric::checked_scratch_index(6_i64)])))) * input_u) + (to_f64(&(to_f64(&(self.candidate[crate::numeric::checked_scratch_index(7_i64)])))) * input_v)) + 1.0_f64;
            if (!f64_isfinite(input_denominator)) || (input_denominator <= 0.0_f64) {
                return false;
            }
        }
        if perf_counter() >= deadline {
            return false;
        }
        for i in 0_i64..9_i64 {
            { let __barry_value = to_f64(&(self.candidate[crate::numeric::checked_scratch_index(i)])); let __barry_index = crate::numeric::checked_scratch_index(i); out[__barry_index] = __barry_value; };
        }
        return true;
    }
}
