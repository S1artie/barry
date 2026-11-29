// Parse-only typed adapter input. This is not an executable numerical model.
#[derive(Debug, Clone)]
pub struct DecodeNumericalLane {
    pub guard_observed: Vec<f64>,
    pub guard_scores: Vec<f64>,
    pub observed: Vec<f32>,
    pub encoded_count: i64,
    pub encoded_first_black: bool,
    pub sum_x: Vec<i64>,
    pub sum_y: Vec<i64>,
    pub guard_error: f64,
    pub guard_amplitude: f64,
}
impl DecodeNumericalLane {
    pub fn new() -> Self {
        let mut __field_guard_observed: Vec<f64> = Vec::<f64>::new();
        let mut __field_guard_scores: Vec<f64> = Vec::<f64>::new();
        let mut __field_observed: Vec<f32> = Vec::<f32>::new();
        let mut __field_encoded_count = 0;
        let mut __field_encoded_first_black = false;
        let mut __field_sum_x: Vec<i64> = Vec::<i64>::new();
        let mut __field_sum_y: Vec<i64> = Vec::<i64>::new();
        let mut __field_guard_error = 0.0;
        let mut __field_guard_amplitude = 0.0;
        '__ctor_27: {
            __field_guard_observed = vec![0.0_f64; usize::try_from(14_i64).expect("negative capacity")];
            __field_guard_scores = vec![0.0_f64; usize::try_from(28_i64).expect("negative capacity")];
            __field_observed = vec![f32(0.0_f64); usize::try_from(28_i64).expect("negative capacity")];
            __field_encoded_count = 0_i64;
            __field_encoded_first_black = false;
            __field_sum_x = vec![0_i64; usize::try_from(8_i64).expect("negative capacity")];
            __field_sum_y = vec![0_i64; usize::try_from(8_i64).expect("negative capacity")];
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
    pub fn correlation_span(&mut self, observed: &[f32], energies: &[f32], digits: i64, side: i64, screen: bool, first_warp: i64, observations: i64, first: i64, stop: i64, output_first: i64, minimum_amplitude: f32, maximum_amplitude: f32, scores: &mut [f32]) {
        let mut index: i64 = 0_i64;
        let mut j: i64 = 0_i64;
        let mut mi: i64 = 0_i64;
        let mut pi: i64 = 0_i64;
        let mut phase: i64 = 0_i64;
        for index in first..stop {
            let mut observation: i64 = index;
            let mut model: i64 = 0_i64;
            let mut pattern: i64 = 0_i64;
            if (!screen) {
                model = ({ let __barry_left: i64 = index; let __barry_right: i64 = 1560_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } });
                let mut warp: i64 = ({ let __barry_left: i64 = ({ let __barry_left: i64 = index; let __barry_right: i64 = 1560_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }); let __barry_right: i64 = 120_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } });
                let mut digit: i64 = ({ let __barry_left: i64 = ({ let __barry_left: i64 = index; let __barry_right: i64 = 120_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }); let __barry_right: i64 = 20_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } });
                pattern = ({ let __barry_left: i64 = index; let __barry_right: i64 = 20_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } });
                observation = (((warp - first_warp) * digits) + digit);
                if ((warp < first_warp) || (digit >= digits) || (observation >= observations)) {
                    continue;
                }
            }
            let mut energy: f32 = energies[usize::try_from(observation).expect("negative scratch index")];
            let mut norm: f32 = f32((0.0_f64) as f64);
            if screen {
                norm = f32_sqrt(barry_core__dn_max32(energy, f32((1e-09_f64) as f64)));
            }
            if screen {
                for j in 0_i64..28_i64 {
                    { let __barry_value = f32_div(observed[usize::try_from(((observation * 28_i64) + j)).expect("negative scratch index")], norm); let __barry_index = usize::try_from(j).expect("negative scratch index"); self.observed[__barry_index] = __barry_value; };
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
                    selected_model = (1_i64 + (mi * 3_i64));
                }
                for pi in 0_i64..patterns {
                    let mut selected_pattern: i64 = pattern;
                    if screen {
                        selected_pattern = pi;
                    }
                    for phase in 0_i64..5_i64 {
                        let mut offset: i64 = (((((selected_model * 40_i64) + (side * 20_i64)) + selected_pattern) * 5_i64) + phase);
                        let mut dot: f32 = f32((0.0_f64) as f64);
                        for j in 0_i64..28_i64 {
                            let mut template: f32 = asset_get_GRAY_DIGITS(((offset * 28_i64) + j));
                            if screen {
                                template = asset_get_GRAY_UNIT_DIGITS(((offset * 28_i64) + j));
                            }
                            let mut value: f32 = observed[usize::try_from(((observation * 28_i64) + j)).expect("negative scratch index")];
                            if screen {
                                value = self.observed[usize::try_from(j).expect("negative scratch index")];
                            }
                            dot = f32_add(dot, f32_mul(value, template));
                        }
                        if screen {
                            dot = barry_core__dn_max32(dot, f32((0.0_f64) as f64));
                            best = barry_core__dn_max32(best, f32_mul(dot, dot));
                        } else {
                            norm = asset_get_GRAY_DIGIT_NORM(offset);
                            let mut amplitude: f32 = f32_div(dot, norm);
                            let mut explained: f32 = f32_div(f32_mul(dot, dot), barry_core__dn_max32(f32_mul(norm, energy), f32((1e-12_f64) as f64)));
                            let mut cost: f32 = f32_add(f32_sub(f32((1.0_f64) as f64), explained), asset_get_GRAY_PHASE_PENALTY(phase));
                            if ((amplitude < minimum_amplitude) || (amplitude > maximum_amplitude) || (dot <= f32((0.0_f64) as f64))) {
                                cost = f32((10.0_f64) as f64);
                            }
                            cost = f32_add(cost, asset_get_GRAY_WARP_PENALTY((first_warp + ({ let __barry_left: i64 = observation; let __barry_right: i64 = digits; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }))));
                            best = barry_core__dn_min32(best, cost);
                        }
                    }
                }
            }
            if screen {
                { let __barry_value = best; let __barry_index = usize::try_from((observation - output_first)).expect("negative scratch index"); scores[__barry_index] = __barry_value; };
            } else {
                { let __barry_value = best; let __barry_index = usize::try_from((((side * 18720_i64) + index) - output_first)).expect("negative scratch index"); scores[__barry_index] = __barry_value; };
            }
        }
    }
}
pub fn asset_get_GRAY_DIGITS(index: i64) -> f32 { static DATA: [f32; 67200] = include!("/parse-only/GRAY_DIGITS.rs"); DATA[usize::try_from(index).expect("negative asset index")] }
pub fn asset_get_GRAY_UNIT_DIGITS(index: i64) -> f32 { static DATA: [f32; 67200] = include!("/parse-only/GRAY_UNIT_DIGITS.rs"); DATA[usize::try_from(index).expect("negative asset index")] }
