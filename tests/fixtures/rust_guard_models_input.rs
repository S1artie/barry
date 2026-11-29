impl DecodeNumericalLane {
    pub fn _guard(&mut self, profile: &[f64], count: i64, minimum_amplitude: f64, maximum_amplitude: f64, kind: i64, position: f64, width: f64) {
        let mut size: i64 = 0_i64;
        let mut j: i64 = 0_i64;
        let mut model: i64 = 0_i64;
        let mut mean: f64 = 0.0_f64;
        let mut axis_norm: f64 = 0.0_f64;
        let mut x: f64 = 0.0_f64;
        let mut axis: f64 = 0.0_f64;
        let mut slope: f64 = 0.0_f64;
        let mut energy: f64 = 0.0_f64;
        let mut best: f64 = 0.0_f64;
        let mut dot: f64 = 0.0_f64;
        let mut norm: f64 = 0.0_f64;
        let mut template: f64 = 0.0_f64;
        let mut amplitude: f64 = 0.0_f64;
        let mut explained: f64 = 0.0_f64;
        let mut first: f64 = 0.0_f64;
        let mut last: f64 = 0.0_f64;
        size = 14_i64;
        if (kind == 1_i64) {
            size = 10_i64;
        }
        mean = 0.0_f64;
        axis_norm = 0.0_f64;
        let mut observed_value: f64;
        for j in 0_i64..size {
            x = asset_get_GRAY_GUARD_0_X(j);
            axis = asset_get_GRAY_GUARD_0_AXIS(j);
            if (kind == 1_i64) {
                x = asset_get_GRAY_GUARD_1_X(j);
                axis = asset_get_GRAY_GUARD_1_AXIS(j);
            } else if (kind == 2_i64) {
                x = asset_get_GRAY_GUARD_2_X(j);
                axis = asset_get_GRAY_GUARD_2_AXIS(j);
            }
            observed_value = (-{ let __barry_arg_1 = count; let __barry_arg_2 = (position + (width * x)); barry_core__dn_sample(&*profile, __barry_arg_1, __barry_arg_2) });
            { let __barry_value = observed_value; let __barry_index = usize::try_from(j).expect("negative scratch index"); self.guard_observed[__barry_index] = __barry_value; };
            mean += observed_value;
            axis_norm += (axis * axis);
        }
        mean /= py_float(&(size));
        slope = 0.0_f64;
        for j in 0_i64..size {
            axis = asset_get_GRAY_GUARD_0_AXIS(j);
            if (kind == 1_i64) {
                axis = asset_get_GRAY_GUARD_1_AXIS(j);
            } else if (kind == 2_i64) {
                axis = asset_get_GRAY_GUARD_2_AXIS(j);
            }
            observed_value = py_float(&(self.guard_observed[usize::try_from(j).expect("negative scratch index")]));
            observed_value = (observed_value - mean);
            { let __barry_value = observed_value; let __barry_index = usize::try_from(j).expect("negative scratch index"); self.guard_observed[__barry_index] = __barry_value; };
            slope += (observed_value * axis);
        }
        slope /= axis_norm;
        energy = 0.0_f64;
        for j in 0_i64..size {
            axis = asset_get_GRAY_GUARD_0_AXIS(j);
            if (kind == 1_i64) {
                axis = asset_get_GRAY_GUARD_1_AXIS(j);
            } else if (kind == 2_i64) {
                axis = asset_get_GRAY_GUARD_2_AXIS(j);
            }
            observed_value = py_float(&(self.guard_observed[usize::try_from(j).expect("negative scratch index")]));
            observed_value = (observed_value - (slope * axis));
            { let __barry_value = observed_value; let __barry_index = usize::try_from(j).expect("negative scratch index"); self.guard_observed[__barry_index] = __barry_value; };
            energy += (observed_value * observed_value);
        }
        best = (-1.0_f64);
        { let __barry_value = 0.0_f64; self.guard_amplitude = __barry_value; };
        for model in 0_i64..12_i64 {
            dot = 0.0_f64;
            norm = asset_get_GRAY_GUARD_0_NORM(model);
            for j in 0_i64..size {
                template = asset_get_GRAY_GUARD_0_TABLE(((model * size) + j));
                if (kind == 1_i64) {
                    template = asset_get_GRAY_GUARD_1_TABLE(((model * size) + j));
                } else if (kind == 2_i64) {
                    template = asset_get_GRAY_GUARD_2_TABLE(((model * size) + j));
                }
                observed_value = py_float(&(self.guard_observed[usize::try_from(j).expect("negative scratch index")]));
                dot += (observed_value * template);
            }
            if (kind == 1_i64) {
                norm = asset_get_GRAY_GUARD_1_NORM(model);
            } else if (kind == 2_i64) {
                norm = asset_get_GRAY_GUARD_2_NORM(model);
            }
            amplitude = ((dot as f64) / (norm as f64));
            explained = (-1.0_f64);
            if ((amplitude >= minimum_amplitude) && (amplitude <= maximum_amplitude) && (dot > 0.0_f64)) {
                explained = (((dot * dot) as f64) / (py_max((norm * energy), 1e-12_f64) as f64));
            }
            if ((model == 0_i64) || (explained > best)) {
                best = explained;
                { let __barry_value = amplitude; self.guard_amplitude = __barry_value; };
            }
        }
        first = asset_get_GRAY_GUARD_0_X(0_i64);
        last = asset_get_GRAY_GUARD_0_X((size - 1_i64));
        if (kind == 1_i64) {
            first = asset_get_GRAY_GUARD_1_X(0_i64);
            last = asset_get_GRAY_GUARD_1_X((size - 1_i64));
        } else if (kind == 2_i64) {
            first = asset_get_GRAY_GUARD_2_X(0_i64);
            last = asset_get_GRAY_GUARD_2_X((size - 1_i64));
        }
        { let __barry_value = (1.0_f64 - best); self.guard_error = __barry_value; };
        if (((position + (width * first)) < 0.0_f64) || ((position + (width * last)) > py_float(&((count - 1_i64)))) || (energy < (py_float(&(size)) * 6.25_f64))) {
            { let __barry_value = f64::INFINITY; self.guard_error = __barry_value; };
        }
    }
}
pub fn asset_get_GRAY_GUARD_0_TABLE(index: i64) -> f64 { static DATA: [f64; 168] = include!("guard0.rs"); DATA[usize::try_from(index).expect("negative asset index")] }
pub fn asset_get_GRAY_GUARD_1_TABLE(index: i64) -> f64 { static DATA: [f64; 120] = include!("guard1.rs"); DATA[usize::try_from(index).expect("negative asset index")] }
pub fn asset_get_GRAY_GUARD_2_TABLE(index: i64) -> f64 { static DATA: [f64; 168] = include!("guard2.rs"); DATA[usize::try_from(index).expect("negative asset index")] }
