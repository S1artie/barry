// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//
//! Local finder-border fitting. Sampled points and quadrilateral controls are scratch retained by one finder. Image coordinates use x right/y down; pitch is pixels per module. Partial work is not a completed pose, and every stage shares the original absolute deadline.

// One-time import of authenticated adapted Rust; recognition arithmetic preserved.
use crate::algorithm::*;

/// Return the horizontal pixel step for the eight-direction border walk; directions 0–7 enumerate neighboring cells.
pub fn barry_core__finder_step_x(direction: i64) -> i64 {
    if (direction == 0_i64) || (direction == 1_i64) || (direction == 7_i64) {
        return -1_i64;
    }
    if (direction == 3_i64) || (direction == 4_i64) || (direction == 5_i64) {
        return 1_i64;
    }
    return 0_i64;
}

/// Return the vertical pixel step for the eight-direction border walk; positive y points down the image.
pub fn barry_core__finder_step_y(direction: i64) -> i64 {
    if (direction == 1_i64) || (direction == 2_i64) || (direction == 3_i64) {
        return -1_i64;
    }
    if (direction == 5_i64) || (direction == 6_i64) || (direction == 7_i64) {
        return 1_i64;
    }
    return 0_i64;
}

/// Single-owner local finder fitter with fixed reusable border and geometry buffers.
#[derive(Debug)]
pub struct QRSourceFinder {
    /// Reusable interleaved coordinate scratch; image observations are x/y source pixels and unprojected observations are u/v modules.
    pub points: crate::buffers::F64Buffer,
    /// Reusable grayscale observation values paired with valid flags; invalid observations carry no image evidence.
    pub values: crate::buffers::F64Buffer,
    /// Reusable observation validity/status slots; interpret with the stage that populated them.
    pub valid: crate::buffers::I64Buffer,
    /// Reusable local finder binary-cell scratch.
    pub cells: crate::buffers::I64Buffer,
    /// Reusable traced finder-border indices, not source payload bytes.
    pub border: crate::buffers::I64Buffer,
    /// Four interleaved source-pixel corner pairs for the active geometry.
    pub corners: crate::buffers::F64Buffer,
    /// Reusable correspondences packed as module u/v and source-pixel x/y.
    pub controls: crate::buffers::F64Buffer,
    /// Reusable floating-point normal-equation scratch for geometry fitting.
    pub normal: crate::buffers::F64Buffer,
    /// Reusable augmented-equation scratch; overwritten by elimination.
    pub equation: crate::buffers::F64Buffer,
    /// Module-to-source projective coefficients; denominator uses the final implicit unit coefficient.
    pub homography: crate::buffers::F64Buffer,
    /// Whether work completed without deadline interruption; this is not a decode-success flag.
    pub complete: bool,
    /// Current geometric fitting error used for candidate comparison, not a calibrated probability.
    pub fit_error: f64,
}

impl QRSourceFinder {
    /// Construct the owner and allocate its reusable scratch once; subsequent operations overwrite active prefixes.
    pub fn new() -> Self {
        let mut __field_points: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_values: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_valid: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_cells: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_border: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_corners: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_controls: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_normal: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_equation: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_homography: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_complete = false;
        let mut __field_fit_error = 0.0;
        '__ctor_13: {
            __field_points = crate::buffers::filled_f64(0.0_f64, usize::try_from(4096_i64).expect("negative capacity"));
            __field_values = crate::buffers::filled_f64(0.0_f64, usize::try_from(2048_i64).expect("negative capacity"));
            __field_valid = crate::buffers::filled_i64(0_i64, usize::try_from(2048_i64).expect("negative capacity"));
            __field_cells = crate::buffers::filled_i64(0_i64, usize::try_from(1024_i64).expect("negative capacity"));
            __field_border = crate::buffers::filled_i64(0_i64, usize::try_from(1024_i64).expect("negative capacity"));
            __field_corners = crate::buffers::filled_f64(0.0_f64, usize::try_from(8_i64).expect("negative capacity"));
            __field_controls = crate::buffers::filled_f64(0.0_f64, usize::try_from(256_i64).expect("negative capacity"));
            __field_normal = crate::buffers::filled_f64(0.0_f64, usize::try_from(72_i64).expect("negative capacity"));
            __field_equation = crate::buffers::filled_f64(0.0_f64, usize::try_from(9_i64).expect("negative capacity"));
            __field_homography = crate::buffers::filled_f64(0.0_f64, usize::try_from(9_i64).expect("negative capacity"));
            __field_complete = true;
            __field_fit_error = 1.0_f64;
        }
        QRSourceFinder {
            points: __field_points,
            values: __field_values,
            valid: __field_valid,
            cells: __field_cells,
            border: __field_border,
            corners: __field_corners,
            controls: __field_controls,
            normal: __field_normal,
            equation: __field_equation,
            homography: __field_homography,
            complete: __field_complete,
            fit_error: __field_fit_error,
        }
    }

    /// Sample a local finder neighborhood, identify and trace its connected border, fit a quadrilateral and derive source-pixel controls using the original deadline.
    pub(crate) fn fit(&mut self, numerics: &mut QRNumerics, pixels: BarryGray, width: i64, height: i64, stride: i64, x: f64, y: f64, pitch: f64, threshold: f64, polarity: i64, deadline: f64) -> i64 {
        { let __barry_value = true; self.complete = __barry_value; };
        { let __barry_value = 1.0_f64; self.fit_error = __barry_value; };
        if perf_counter() >= deadline {
            { let __barry_value = false; self.complete = __barry_value; };
            return 0_i64;
        }
        if !{ let __barry_arg_0 = x; let __barry_arg_1 = y; let __barry_arg_2 = pitch; let __barry_arg_4 = deadline; numerics.local_finder_points(__barry_arg_0, __barry_arg_1, __barry_arg_2, &mut self.points, __barry_arg_4) } {
            { let __barry_value = false; self.complete = __barry_value; };
            return 0_i64;
        }
        if !{ let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = 1024_i64; let __barry_arg_8 = deadline; numerics.sample_points(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &self.points, __barry_arg_5, &mut self.values, &mut self.valid, __barry_arg_8) } {
            { let __barry_value = false; self.complete = __barry_value; };
            return 0_i64;
        }
        let observed: i64 = { let __barry_arg_2 = threshold; let __barry_arg_3 = polarity; let __barry_arg_5 = deadline; numerics.local_finder_bits(&self.values, &self.valid, __barry_arg_2, __barry_arg_3, &mut self.cells, __barry_arg_5) };
        if observed < 0_i64 {
            { let __barry_value = false; self.complete = __barry_value; };
            return 0_i64;
        }
        if observed != 1024_i64 {
            return 0_i64;
        }
        if perf_counter() >= deadline {
            { let __barry_value = false; self.complete = __barry_value; };
            return 0_i64;
        }
        if to_i64(&(to_i64(&(self.cells[crate::numeric::checked_scratch_index(528_i64)])))) == 0_i64 {
            return -1_i64;
        }
        let connected: i64 = self._component(deadline);
        if perf_counter() >= deadline {
            { let __barry_value = false; self.complete = __barry_value; };
            return 0_i64;
        }
        if connected <= 0_i64 {
            return connected;
        }
        let count: i64 = self._trace(deadline);
        if perf_counter() >= deadline {
            { let __barry_value = false; self.complete = __barry_value; };
            return 0_i64;
        }
        if count <= 0_i64 {
            return count;
        }
        let result: i64 = self._quadrilateral(count, deadline);
        if perf_counter() >= deadline {
            { let __barry_value = false; self.complete = __barry_value; };
            return 0_i64;
        }
        if result <= 0_i64 {
            return result;
        }
        let controlled: bool = self._controls(x, y, pitch, deadline);
        if perf_counter() >= deadline {
            { let __barry_value = false; self.complete = __barry_value; };
            return 0_i64;
        }
        if !controlled {
            return 0_i64;
        }
        let solved: bool = { let __barry_arg_1 = 4_i64; let __barry_arg_2 = 21_i64; numerics.solve_projective(&self.controls, __barry_arg_1, __barry_arg_2, &mut self.normal, &mut self.equation, &mut self.homography) };
        if perf_counter() >= deadline {
            { let __barry_value = false; self.complete = __barry_value; };
            return 0_i64;
        }
        if !solved {
            return 0_i64;
        }
        let _i: i64 = 0_i64;
        let mut best_errors: i64 = 49_i64;
        let mut uncertain: bool = false;
        for attempt in 0_i64..5_i64 {
            let mut row: i64;
            if attempt > 0_i64 {
                if perf_counter() >= deadline {
                    { let __barry_value = false; self.complete = __barry_value; };
                    return 0_i64;
                }
                let mut scale: f64 = 1.125_f64;
                if attempt == 2_i64 {
                    scale = 0.875_f64;
                } else if attempt == 3_i64 {
                    scale = 1.25_f64;
                } else if attempt == 4_i64 {
                    scale = 0.75_f64;
                }
                let shift: f64 = 3.5_f64 * (1.0_f64 - scale);
                let denominator: f64 = ((to_f64(&(to_f64(&(self.equation[crate::numeric::checked_scratch_index(6_i64)])))) * shift) + (to_f64(&(to_f64(&(self.equation[crate::numeric::checked_scratch_index(7_i64)])))) * shift)) + to_f64(&(to_f64(&(self.equation[crate::numeric::checked_scratch_index(8_i64)]))));
                if (!f64_isfinite(denominator)) || ((denominator).abs() < 1e-10_f64) {
                    uncertain = true;
                    continue;
                }
                let mut model_valid: bool = true;
                for row in 0_i64..3_i64 {
                    let offset: i64 = 3_i64 * row;
                    let a: f64 = to_f64(&(to_f64(&(self.equation[crate::numeric::checked_scratch_index(offset)]))));
                    let b: f64 = to_f64(&(to_f64(&(self.equation[crate::numeric::checked_scratch_index(offset + 1_i64)]))));
                    let c: f64 = to_f64(&(to_f64(&(self.equation[crate::numeric::checked_scratch_index(offset + 2_i64)]))));
                    { let __barry_value = ((a * scale) as f64) / (denominator as f64); let __barry_index = crate::numeric::checked_scratch_index(offset); self.homography[__barry_index] = __barry_value; };
                    { let __barry_value = ((b * scale) as f64) / (denominator as f64); let __barry_index = crate::numeric::checked_scratch_index(offset + 1_i64); self.homography[__barry_index] = __barry_value; };
                    { let __barry_value = ((((a * shift) + (b * shift)) + c) as f64) / (denominator as f64); let __barry_index = crate::numeric::checked_scratch_index(offset + 2_i64); self.homography[__barry_index] = __barry_value; };
                }
                for i in 0_i64..9_i64 {
                    if !f64_isfinite(to_f64(&(to_f64(&(self.homography[crate::numeric::checked_scratch_index(i)]))))) {
                        model_valid = false;
                    }
                }
                if !model_valid {
                    uncertain = true;
                    continue;
                }
            }
            for i in 0_i64..49_i64 {
                if (({ let __barry_left: i64 = i; let __barry_right: i64 = 7_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                    { let __barry_value = false; self.complete = __barry_value; };
                    return 0_i64;
                }
                { let __barry_value = to_f64(&(({ let __barry_left: i64 = i; let __barry_right: i64 = 7_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }))) + 0.5_f64; let __barry_index = crate::numeric::checked_scratch_index(2_i64 * i); self.points[__barry_index] = __barry_value; };
                { let __barry_value = to_f64(&(({ let __barry_left: i64 = i; let __barry_right: i64 = 7_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }))) + 0.5_f64; let __barry_index = crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64); self.points[__barry_index] = __barry_value; };
            }
            if !{ let __barry_arg_2 = 49_i64; let __barry_arg_3 = deadline; numerics.project_points(&self.homography, &mut self.points, __barry_arg_2, __barry_arg_3) } {
                { let __barry_value = false; self.complete = __barry_value; };
                return 0_i64;
            }
            if !{ let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = 49_i64; let __barry_arg_8 = deadline; numerics.sample_points(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &self.points, __barry_arg_5, &mut self.values, &mut self.valid, __barry_arg_8) } {
                { let __barry_value = false; self.complete = __barry_value; };
                return 0_i64;
            }
            let mut errors: i64 = 0_i64;
            let mut observed_model: bool = true;
            for i in 0_i64..49_i64 {
                if (({ let __barry_left: i64 = i; let __barry_right: i64 = 7_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                    { let __barry_value = false; self.complete = __barry_value; };
                    return 0_i64;
                }
                let value: f64 = to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(i)]))));
                if (to_i64(&(to_i64(&(self.valid[crate::numeric::checked_scratch_index(i)])))) == 0_i64) || (!f64_isfinite(value)) {
                    observed_model = false;
                    break;
                }
                let col: i64 = { let __barry_left: i64 = i; let __barry_right: i64 = 7_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
                row = { let __barry_left: i64 = i; let __barry_right: i64 = 7_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
                let mut expected: i64 = 0_i64;
                if (col == 0_i64) || (col == 6_i64) || (row == 0_i64) || (row == 6_i64) || ((col >= 2_i64) && (col <= 4_i64) && (row >= 2_i64) && (row <= 4_i64)) {
                    expected = 1_i64;
                }
                let actual: i64 = to_i64(&((value < threshold))) ^ polarity;
                if actual != expected {
                    errors += 1_i64;
                }
            }
            if perf_counter() >= deadline {
                { let __barry_value = false; self.complete = __barry_value; };
                return 0_i64;
            }
            if !observed_model {
                if attempt == 0_i64 {
                    return 0_i64;
                }
                uncertain = true;
                continue;
            }
            let error: f64 = (to_f64(&(errors)) as f64) / (49.0_f64 as f64);
            if error < 0.2_f64 {
                { let __barry_value = error; self.fit_error = __barry_value; };
                return 1_i64;
            }
            if attempt == 0_i64 {
                for i in 0_i64..9_i64 {
                    { let __barry_value = to_f64(&(to_f64(&(self.homography[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.equation[__barry_index] = __barry_value; };
                    { let __barry_value = to_f64(&(to_f64(&(self.homography[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(16_i64 + i); self.controls[__barry_index] = __barry_value; };
                }
                best_errors = errors;
            } else if errors < best_errors {
                for i in 0_i64..9_i64 {
                    { let __barry_value = to_f64(&(to_f64(&(self.homography[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(16_i64 + i); self.controls[__barry_index] = __barry_value; };
                }
                best_errors = errors;
            }
        }
        for i in 0_i64..9_i64 {
            { let __barry_value = to_f64(&(to_f64(&(self.controls[crate::numeric::checked_scratch_index(16_i64 + i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.homography[__barry_index] = __barry_value; };
        }
        if perf_counter() >= deadline {
            { let __barry_value = false; self.complete = __barry_value; };
            return 0_i64;
        }
        { let __barry_value = (to_f64(&(best_errors)) as f64) / (49.0_f64 as f64); self.fit_error = __barry_value; };
        return if uncertain { 0_i64 } else { -1_i64 };
    }

    /// Find the connected finder component in the local binary scratch; return its status/count without allocating a new image.
    pub fn _component(&mut self, deadline: f64) -> i64 {
        for axis in 0_i64..4_i64 {
            if perf_counter() >= deadline {
                { let __barry_value = false; self.complete = __barry_value; };
                return 0_i64;
            }
            let direction: i64 = axis * 2_i64;
            let step: i64 = barry_core__finder_step_x(direction) + (32_i64 * barry_core__finder_step_y(direction));
            let length: i64 = if axis < 2_i64 { 16_i64 } else { 15_i64 };
            let mut connected: bool = true;
            for distance in 1_i64..(length + 1_i64) {
                if to_i64(&(to_i64(&(self.cells[crate::numeric::checked_scratch_index(528_i64 + (distance * step))])))) == 0_i64 {
                    connected = false;
                    break;
                }
            }
            if connected {
                return -1_i64;
            }
        }
        { let __barry_value = 528_i64; let __barry_index = crate::numeric::checked_scratch_index(0_i64); self.border[__barry_index] = __barry_value; };
        { let __barry_value = 2_i64; let __barry_index = crate::numeric::checked_scratch_index(528_i64); self.cells[__barry_index] = __barry_value; };
        let mut tail: i64 = 1_i64;
        for head in 0_i64..1024_i64 {
            if (({ let __barry_left: i64 = head; let __barry_right: i64 = 32_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                { let __barry_value = false; self.complete = __barry_value; };
                return 0_i64;
            }
            if head >= tail {
                break;
            }
            let index: i64 = to_i64(&(to_i64(&(self.border[crate::numeric::checked_scratch_index(head)]))));
            let cx: i64 = { let __barry_left: i64 = index; let __barry_right: i64 = 32_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            let cy: i64 = { let __barry_left: i64 = index; let __barry_right: i64 = 32_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
            if (cx == 0_i64) || (cy == 0_i64) || (cx == 31_i64) || (cy == 31_i64) {
                return -1_i64;
            }
            let mut next_index: i64 = index - 1_i64;
            if to_i64(&(to_i64(&(self.cells[crate::numeric::checked_scratch_index(next_index)])))) == 1_i64 {
                { let __barry_value = 2_i64; let __barry_index = crate::numeric::checked_scratch_index(next_index); self.cells[__barry_index] = __barry_value; };
                { let __barry_value = next_index; let __barry_index = crate::numeric::checked_scratch_index(tail); self.border[__barry_index] = __barry_value; };
                tail += 1_i64;
            }
            next_index = index - 32_i64;
            if to_i64(&(to_i64(&(self.cells[crate::numeric::checked_scratch_index(next_index)])))) == 1_i64 {
                { let __barry_value = 2_i64; let __barry_index = crate::numeric::checked_scratch_index(next_index); self.cells[__barry_index] = __barry_value; };
                { let __barry_value = next_index; let __barry_index = crate::numeric::checked_scratch_index(tail); self.border[__barry_index] = __barry_value; };
                tail += 1_i64;
            }
            next_index = index + 1_i64;
            if to_i64(&(to_i64(&(self.cells[crate::numeric::checked_scratch_index(next_index)])))) == 1_i64 {
                { let __barry_value = 2_i64; let __barry_index = crate::numeric::checked_scratch_index(next_index); self.cells[__barry_index] = __barry_value; };
                { let __barry_value = next_index; let __barry_index = crate::numeric::checked_scratch_index(tail); self.border[__barry_index] = __barry_value; };
                tail += 1_i64;
            }
            next_index = index + 32_i64;
            if to_i64(&(to_i64(&(self.cells[crate::numeric::checked_scratch_index(next_index)])))) == 1_i64 {
                { let __barry_value = 2_i64; let __barry_index = crate::numeric::checked_scratch_index(next_index); self.cells[__barry_index] = __barry_value; };
                { let __barry_value = next_index; let __barry_index = crate::numeric::checked_scratch_index(tail); self.border[__barry_index] = __barry_value; };
                tail += 1_i64;
            }
        }
        if perf_counter() >= deadline {
            { let __barry_value = false; self.complete = __barry_value; };
            return 0_i64;
        }
        return 1_i64;
    }

    /// Walk the component boundary with eight-neighbor steps into the reusable border buffer, checking the shared deadline.
    pub fn _trace(&mut self, deadline: f64) -> i64 {
        let mut left: i64 = 16_i64;
        for _i in 0_i64..16_i64 {
            if perf_counter() >= deadline {
                { let __barry_value = false; self.complete = __barry_value; };
                return 0_i64;
            }
            if to_i64(&(to_i64(&(self.cells[crate::numeric::checked_scratch_index(((16_i64 * 32_i64) + left) - 1_i64)])))) == 0_i64 {
                break;
            }
            left -= 1_i64;
        }
        if left == 0_i64 {
            return -1_i64;
        }
        let mut cx: i64 = left;
        let mut cy: i64 = 16_i64;
        let mut bx: i64 = left - 1_i64;
        let mut by: i64 = 16_i64;
        let mut first_x: i64 = -1_i64;
        let mut first_y: i64 = -1_i64;
        let mut count: i64 = 0_i64;
        for step in 0_i64..512_i64 {
            if (({ let __barry_left: i64 = step; let __barry_right: i64 = 32_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                { let __barry_value = false; self.complete = __barry_value; };
                return 0_i64;
            }
            if (cx <= 0_i64) || (cy <= 0_i64) || (cx >= 31_i64) || (cy >= 31_i64) {
                return -1_i64;
            }
            { let __barry_value = cx; let __barry_index = crate::numeric::checked_scratch_index(2_i64 * count); self.border[__barry_index] = __barry_value; };
            { let __barry_value = cy; let __barry_index = crate::numeric::checked_scratch_index((2_i64 * count) + 1_i64); self.border[__barry_index] = __barry_value; };
            count += 1_i64;
            let mut back: i64 = -1_i64;
            let mut direction: i64;
            for direction in 0_i64..8_i64 {
                if (barry_core__finder_step_x(direction) == (bx - cx)) && (barry_core__finder_step_y(direction) == (by - cy)) {
                    back = direction;
                    break;
                }
            }
            if back < 0_i64 {
                return 0_i64;
            }
            let mut chosen: i64 = -1_i64;
            let mut nx: i64 = cx;
            let mut ny: i64 = cy;
            for offset in 1_i64..9_i64 {
                direction = { let __barry_left: i64 = back + offset; let __barry_right: i64 = 8_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
                nx = cx + barry_core__finder_step_x(direction);
                ny = cy + barry_core__finder_step_y(direction);
                if to_i64(&(to_i64(&(self.cells[crate::numeric::checked_scratch_index((ny * 32_i64) + nx)])))) == 2_i64 {
                    chosen = direction;
                    break;
                }
            }
            if chosen < 0_i64 {
                return -1_i64;
            }
            if first_x < 0_i64 {
                first_x = nx;
                first_y = ny;
            } else if (cx == left) && (cy == 16_i64) && (nx == first_x) && (ny == first_y) {
                count -= 1_i64;
                if perf_counter() >= deadline {
                    { let __barry_value = false; self.complete = __barry_value; };
                    return 0_i64;
                }
                if count < 8_i64 {
                    return -1_i64;
                }
                return count;
            }
            let previous: i64 = { let __barry_left: i64 = chosen + 7_i64; let __barry_right: i64 = 8_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            bx = cx + barry_core__finder_step_x(previous);
            by = cy + barry_core__finder_step_y(previous);
            cx = nx;
            cy = ny;
        }
        return 0_i64;
    }

    /// Reduce the traced count-point border to four corners; reject degenerate geometry rather than publishing a fitted pose.
    pub fn _quadrilateral(&mut self, count: i64, deadline: f64) -> i64 {
        let mut ax: i64 = to_i64(&(to_i64(&(self.border[crate::numeric::checked_scratch_index(0_i64)]))));
        let mut ay: i64 = to_i64(&(to_i64(&(self.border[crate::numeric::checked_scratch_index(1_i64)]))));
        let mut bx: i64 = ax;
        let mut by: i64 = ay;
        let mut farthest: i64 = -1_i64;
        let mut distance: i64;
        let _i: i64;
        let mut qx: i64;
        let mut qy: i64;
        for i in 0_i64..count {
            if (({ let __barry_left: i64 = i; let __barry_right: i64 = 32_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                { let __barry_value = false; self.complete = __barry_value; };
                return 0_i64;
            }
            qx = to_i64(&(to_i64(&(self.border[crate::numeric::checked_scratch_index(2_i64 * i)]))));
            qy = to_i64(&(to_i64(&(self.border[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)]))));
            distance = ((qx - ax) * (qx - ax)) + ((qy - ay) * (qy - ay));
            if distance > farthest {
                farthest = distance;
                bx = qx;
                by = qy;
            }
        }
        ax = bx;
        ay = by;
        farthest = -1_i64;
        for i in 0_i64..count {
            if (({ let __barry_left: i64 = i; let __barry_right: i64 = 32_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                { let __barry_value = false; self.complete = __barry_value; };
                return 0_i64;
            }
            qx = to_i64(&(to_i64(&(self.border[crate::numeric::checked_scratch_index(2_i64 * i)]))));
            qy = to_i64(&(to_i64(&(self.border[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)]))));
            distance = ((qx - ax) * (qx - ax)) + ((qy - ay) * (qy - ay));
            if distance > farthest {
                farthest = distance;
                bx = qx;
                by = qy;
            }
        }
        let mut positive: i64 = 0_i64;
        let mut negative: i64 = 0_i64;
        let mut px: i64 = ax;
        let mut py: i64 = ay;
        let mut nx: i64 = ax;
        let mut ny: i64 = ay;
        for i in 0_i64..count {
            if (({ let __barry_left: i64 = i; let __barry_right: i64 = 32_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                { let __barry_value = false; self.complete = __barry_value; };
                return 0_i64;
            }
            qx = to_i64(&(to_i64(&(self.border[crate::numeric::checked_scratch_index(2_i64 * i)]))));
            qy = to_i64(&(to_i64(&(self.border[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)]))));
            let cross: i64 = ((bx - ax) * (qy - ay)) - ((by - ay) * (qx - ax));
            if cross > positive {
                positive = cross;
                px = qx;
                py = qy;
            }
            if cross < negative {
                negative = cross;
                nx = qx;
                ny = qy;
            }
        }
        if (positive <= 0_i64) || (negative >= 0_i64) {
            return -1_i64;
        }
        { let __barry_value = to_f64(&(ax)); let __barry_index = crate::numeric::checked_scratch_index(0_i64); self.controls[__barry_index] = __barry_value; };
        { let __barry_value = to_f64(&(ay)); let __barry_index = crate::numeric::checked_scratch_index(1_i64); self.controls[__barry_index] = __barry_value; };
        { let __barry_value = to_f64(&(nx)); let __barry_index = crate::numeric::checked_scratch_index(2_i64); self.controls[__barry_index] = __barry_value; };
        { let __barry_value = to_f64(&(ny)); let __barry_index = crate::numeric::checked_scratch_index(3_i64); self.controls[__barry_index] = __barry_value; };
        { let __barry_value = to_f64(&(bx)); let __barry_index = crate::numeric::checked_scratch_index(4_i64); self.controls[__barry_index] = __barry_value; };
        { let __barry_value = to_f64(&(by)); let __barry_index = crate::numeric::checked_scratch_index(5_i64); self.controls[__barry_index] = __barry_value; };
        { let __barry_value = to_f64(&(px)); let __barry_index = crate::numeric::checked_scratch_index(6_i64); self.controls[__barry_index] = __barry_value; };
        { let __barry_value = to_f64(&(py)); let __barry_index = crate::numeric::checked_scratch_index(7_i64); self.controls[__barry_index] = __barry_value; };
        let mut origin: i64 = 0_i64;
        for i in 1_i64..4_i64 {
            if (to_f64(&(to_f64(&(self.controls[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)])))) < to_f64(&(to_f64(&(self.controls[crate::numeric::checked_scratch_index((2_i64 * origin) + 1_i64)]))))) || ((to_f64(&(to_f64(&(self.controls[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)])))) == to_f64(&(to_f64(&(self.controls[crate::numeric::checked_scratch_index((2_i64 * origin) + 1_i64)]))))) && (to_f64(&(to_f64(&(self.controls[crate::numeric::checked_scratch_index(2_i64 * i)])))) < to_f64(&(to_f64(&(self.controls[crate::numeric::checked_scratch_index(2_i64 * origin)])))))) {
                origin = i;
            }
        }
        for i in 0_i64..4_i64 {
            let source: i64 = { let __barry_left: i64 = origin + i; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            { let __barry_value = to_f64(&(to_f64(&(self.controls[crate::numeric::checked_scratch_index(2_i64 * source)])))); let __barry_index = crate::numeric::checked_scratch_index(2_i64 * i); self.corners[__barry_index] = __barry_value; };
            { let __barry_value = to_f64(&(to_f64(&(self.controls[crate::numeric::checked_scratch_index((2_i64 * source) + 1_i64)])))); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64); self.corners[__barry_index] = __barry_value; };
        }
        if perf_counter() >= deadline {
            { let __barry_value = false; self.complete = __barry_value; };
            return 0_i64;
        }
        return 1_i64;
    }

    /// Map local fitted corners around (x, y) back to source pixels using pitch in pixels per module.
    pub fn _controls(&mut self, x: f64, y: f64, pitch: f64, deadline: f64) -> bool {
        for i in 0_i64..4_i64 {
            if perf_counter() >= deadline {
                { let __barry_value = false; self.complete = __barry_value; };
                return false;
            }
            let previous: i64 = { let __barry_left: i64 = i + 3_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            let following: i64 = { let __barry_left: i64 = i + 1_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            let qx: f64 = to_f64(&(to_f64(&(self.corners[crate::numeric::checked_scratch_index(2_i64 * i)]))));
            let qy: f64 = to_f64(&(to_f64(&(self.corners[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)]))));
            let mut ex: f64 = qx - to_f64(&(to_f64(&(self.corners[crate::numeric::checked_scratch_index(2_i64 * previous)]))));
            let mut ey: f64 = qy - to_f64(&(to_f64(&(self.corners[crate::numeric::checked_scratch_index((2_i64 * previous) + 1_i64)]))));
            let mut length: f64 = sqrt((ex * ex) + (ey * ey));
            if length <= 0.0_f64 {
                return false;
            }
            let n1x: f64 = (ey as f64) / (length as f64);
            let n1y: f64 = ((-ex) as f64) / (length as f64);
            ex = to_f64(&(to_f64(&(self.corners[crate::numeric::checked_scratch_index(2_i64 * following)])))) - qx;
            ey = to_f64(&(to_f64(&(self.corners[crate::numeric::checked_scratch_index((2_i64 * following) + 1_i64)])))) - qy;
            length = sqrt((ex * ex) + (ey * ey));
            if length <= 0.0_f64 {
                return false;
            }
            let n2x: f64 = (ey as f64) / (length as f64);
            let n2y: f64 = ((-ex) as f64) / (length as f64);
            let determinant: f64 = (n1x * n2y) - (n1y * n2x);
            if (determinant).abs() < 1e-10_f64 {
                return false;
            }
            let expanded_x: f64 = qx + (((0.5_f64 * (n2y - n1y)) as f64) / (determinant as f64));
            let expanded_y: f64 = qy + (((0.5_f64 * (n1x - n2x)) as f64) / (determinant as f64));
            { let __barry_value = to_f64(&((if (i == 0_i64) || (i == 3_i64) { 2.0_f64 } else { 5.0_f64 }))); let __barry_index = crate::numeric::checked_scratch_index(4_i64 * i); self.controls[__barry_index] = __barry_value; };
            { let __barry_value = to_f64(&((if i < 2_i64 { 2.0_f64 } else { 5.0_f64 }))); let __barry_index = crate::numeric::checked_scratch_index((4_i64 * i) + 1_i64); self.controls[__barry_index] = __barry_value; };
            { let __barry_value = x + (((expanded_x - 16.0_f64) * 0.25_f64) * pitch); let __barry_index = crate::numeric::checked_scratch_index((4_i64 * i) + 2_i64); self.controls[__barry_index] = __barry_value; };
            { let __barry_value = y + (((expanded_y - 16.0_f64) * 0.25_f64) * pitch); let __barry_index = crate::numeric::checked_scratch_index((4_i64 * i) + 3_i64); self.controls[__barry_index] = __barry_value; };
        }
        if perf_counter() >= deadline {
            { let __barry_value = false; self.complete = __barry_value; };
            return false;
        }
        return true;
    }
}
