// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT AND Apache-2.0
// Copyright (c) 2026 Barry contributors.
//! Code93 recognition separates six-run physical matching from C/K checksum validation
//! and full-ASCII shift-pair rendering. Pair-sum buckets bound template lookup; competing
//! local fits must be separated before grammar/checksum admission. The terminal bar and
//! quiet run are checked independently of the stop word. Code scratch is reused.

// One-time import of authenticated adapted Rust; recognition arithmetic preserved.
use crate::algorithm::*;

/// Return six packed 3-bit run widths for code 0..=47, including shift and framing codes; invalid codes return zero.
pub fn code93_pattern(code: i64) -> i64 {
    if (code < 0_i64) || (code > 47_i64) {
        return 0_i64;
    }
    if code < 24_i64 {
        if code < 12_i64 {
            if code < 6_i64 {
                if code < 3_i64 {
                    if code < 1_i64 {
                        return 70233_i64;
                    }
                    if code < 2_i64 {
                        return 103497_i64;
                    }
                    return 71241_i64;
                }
                if code < 4_i64 {
                    return 38985_i64;
                }
                if code < 5_i64 {
                    return 102993_i64;
                }
                return 70737_i64;
            }
            if code < 9_i64 {
                if code < 7_i64 {
                    return 38481_i64;
                }
                if code < 8_i64 {
                    return 135753_i64;
                }
                return 37977_i64;
            }
            if code < 10_i64 {
                return 37473_i64;
            }
            if code < 11_i64 {
                return 102986_i64;
            }
            return 70730_i64;
        }
        if code < 18_i64 {
            if code < 15_i64 {
                if code < 13_i64 {
                    return 38474_i64;
                }
                if code < 14_i64 {
                    return 70226_i64;
                }
                return 37970_i64;
            }
            if code < 16_i64 {
                return 37466_i64;
            }
            if code < 17_i64 {
                return 103049_i64;
            }
            return 70793_i64;
        }
        if code < 21_i64 {
            if code < 19_i64 {
                return 38537_i64;
            }
            if code < 20_i64 {
                return 70289_i64;
            }
            return 37529_i64;
        }
        if code < 22_i64 {
            return 107081_i64;
        }
        if code < 23_i64 {
            return 74825_i64;
        }
        return 42569_i64;
    }
    if code < 36_i64 {
        if code < 30_i64 {
            if code < 27_i64 {
                if code < 25_i64 {
                    return 74321_i64;
                }
                if code < 26_i64 {
                    return 41561_i64;
                }
                return 70282_i64;
            }
            if code < 28_i64 {
                return 38026_i64;
            }
            if code < 29_i64 {
                return 74314_i64;
            }
            return 42058_i64;
        }
        if code < 33_i64 {
            if code < 31_i64 {
                return 41554_i64;
            }
            if code < 32_i64 {
                return 37522_i64;
            }
            return 74377_i64;
        }
        if code < 34_i64 {
            return 42121_i64;
        }
        if code < 35_i64 {
            return 41617_i64;
        }
        return 37585_i64;
    }
    if code < 42_i64 {
        if code < 39_i64 {
            if code < 37_i64 {
                return 45649_i64;
            }
            if code < 38_i64 {
                return 70219_i64;
            }
            return 37963_i64;
        }
        if code < 40_i64 {
            return 37459_i64;
        }
        if code < 41_i64 {
            return 45705_i64;
        }
        return 41673_i64;
    }
    if code < 45_i64 {
        if code < 43_i64 {
            return 45642_i64;
        }
        if code < 44_i64 {
            return 42065_i64;
        }
        return 37515_i64;
    }
    if code < 46_i64 {
        return 41547_i64;
    }
    if code < 47_i64 {
        return 38033_i64;
    }
    return 49737_i64;
}

/// Map basic payload codes 0..=42 to ASCII scalar values; return -1 for shift/framing/invalid codes.
pub fn code93_ascii(code: i64) -> i64 {
    if (code < 0_i64) || (code > 42_i64) {
        return -1_i64;
    }
    if code < 10_i64 {
        return 48_i64 + code;
    }
    if code < 36_i64 {
        return 55_i64 + code;
    }
    if code == 36_i64 {
        return 45_i64;
    }
    if code == 37_i64 {
        return 46_i64;
    }
    if code == 38_i64 {
        return 32_i64;
    }
    if code == 39_i64 {
        return 36_i64;
    }
    if code == 40_i64 {
        return 47_i64;
    }
    if code == 41_i64 {
        return 43_i64;
    }
    return 37_i64;
}

/// Reusable Code93Decoder state. Scratch belongs to this owner and is overwritten between calls;
/// result fields must be consumed only after the corresponding recognition/refinement succeeds.
#[derive(Debug)]
pub struct Code93Decoder {
    /// Reusable accepted payload text; empty after reset or failed recognition.
    pub text: String,
    /// Canonical format label for the accepted result; interpret only after successful recognition.
    pub symbology: String,
    /// Inclusive first black run index of the accepted body; -1 after reset/no result.
    pub start_run: i64,
    /// Inclusive last black run index of the accepted body; -1 after reset/no result.
    pub end_run: i64,
    /// Dimensionless accepted fit cost; run decoders reset to 1e30 before searching.
    pub error: f64,
    /// Accepted encoded body length in nominal modules, excluding quiet; zero after reset.
    pub total_modules: i64,
    /// Fixed pair-sum bucket heads; -1 terminates an empty template chain.
    pub _heads: crate::buffers::I64Buffer,
    /// Fixed per-code next links for pair-sum buckets; -1 terminates a chain.
    pub _next: crate::buffers::I64Buffer,
    /// Reusable selected codeword sequence; only the current length is meaningful.
    pub _codes: crate::buffers::I64Buffer,
    /// Reusable local run observations in the matcher's normalized width units.
    pub _observed: crate::buffers::F64Buffer,
    /// Last successfully fitted codeword index; scratch, not a committed payload.
    pub _word: i64,
    /// Dimensionless local match cost, meaningful after successful matching.
    pub _cost: f64,
    /// Last local module width in the input run-width unit.
    pub _module: f64,
    /// Alternating black/white ink bias relative to local narrow/module width.
    pub _bias: f64,
    /// Reusable intermediate rendered text, separate from the accepted result.
    pub _rendered: String,
}

impl Code93Decoder {
    /// Construct the owner and allocate its bounded reusable scratch; no input is retained.
    pub fn new() -> Self {
        let mut __field_text = String::new();
        let mut __field_symbology = String::new();
        let mut __field_start_run = 0;
        let mut __field_end_run = 0;
        let mut __field_error = 0.0;
        let mut __field_total_modules = 0;
        let mut __field__heads: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field__next: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field__codes: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field__observed: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field__word = 0;
        let mut __field__cost = 0.0;
        let mut __field__module = 0.0;
        let mut __field__bias = 0.0;
        let mut __field__rendered = String::new();
        '__ctor_5: {
            __field_text = "".to_string();
            __field_symbology = "CODE_93".to_string();
            __field_start_run = -1_i64;
            __field_end_run = -1_i64;
            __field_error = 1e+30_f64;
            __field_total_modules = 0_i64;
            __field__heads = crate::buffers::filled_i64(-1_i64, usize::try_from(36_i64).expect("negative capacity"));
            __field__next = crate::buffers::filled_i64(-1_i64, usize::try_from(48_i64).expect("negative capacity"));
            __field__codes = crate::buffers::filled_i64(0_i64, usize::try_from(122_i64).expect("negative capacity"));
            __field__observed = crate::buffers::filled_f64(0.0_f64, usize::try_from(6_i64).expect("negative capacity"));
            __field__word = -1_i64;
            __field__cost = 1e+30_f64;
            __field__module = 0.0_f64;
            __field__bias = 0.0_f64;
            __field__rendered = "".to_string();
            let mut word: i64 = 0_i64;
            while word < 48_i64 {
                let pattern: i64 = code93_pattern(word);
                let pair0: i64 = (pattern & 7_i64) + ((pattern >> 3_i64) & 7_i64);
                let pair1: i64 = ((pattern >> 6_i64) & 7_i64) + ((pattern >> 9_i64) & 7_i64);
                let bucket: i64 = (pair0 * 6_i64) + pair1;
                { let __barry_value = to_i64(&(__field__heads[crate::numeric::checked_scratch_index(bucket)])); let __barry_index = crate::numeric::checked_scratch_index(word); __field__next[__barry_index] = __barry_value; };
                { let __barry_value = word; let __barry_index = crate::numeric::checked_scratch_index(bucket); __field__heads[__barry_index] = __barry_value; };
                word += 1_i64;
            }
        }
        Code93Decoder {
            text: __field_text,
            symbology: __field_symbology,
            start_run: __field_start_run,
            end_run: __field_end_run,
            error: __field_error,
            total_modules: __field_total_modules,
            _heads: __field__heads,
            _next: __field__next,
            _codes: __field__codes,
            _observed: __field__observed,
            _word: __field__word,
            _cost: __field__cost,
            _module: __field__module,
            _bias: __field__bias,
            _rendered: __field__rendered,
        }
    }

    /// Fit the word at the given run index, using the initial/reference state to constrain scale and ink.
    /// Reject excessive residuals or an insufficient winner/runner margin; publish match scratch only on success.
    pub fn _match(&mut self, runs: &[f64], start: i64, reference: f64, initial: bool) -> bool {
        let mut module: f64 = 0.0_f64;
        let mut i: i64 = 0_i64;
        for i in 0_i64..6_i64 {
            module += (to_f64(&(runs[crate::numeric::checked_scratch_index(start + i)])) as f64) / (9.0_f64 as f64);
        }
        { let __barry_value = module; self._module = __barry_value; };
        if module <= 0.0_f64 {
            return false;
        }
        i = 0_i64;
        for i in 0_i64..6_i64 {
            { let __barry_value = (to_f64(&(runs[crate::numeric::checked_scratch_index(start + i)])) as f64) / (module as f64); let __barry_index = crate::numeric::checked_scratch_index(i); self._observed[__barry_index] = __barry_value; };
        }
        let pair0: f64 = to_f64(&(self._observed[crate::numeric::checked_scratch_index(0_i64)])) + to_f64(&(self._observed[crate::numeric::checked_scratch_index(1_i64)]));
        let pair1: f64 = to_f64(&(self._observed[crate::numeric::checked_scratch_index(2_i64)])) + to_f64(&(self._observed[crate::numeric::checked_scratch_index(3_i64)]));
        let pair2: f64 = to_f64(&(self._observed[crate::numeric::checked_scratch_index(4_i64)])) + to_f64(&(self._observed[crate::numeric::checked_scratch_index(5_i64)]));
        let low0: i64 = to_i64(&(pair0));
        let low1: i64 = to_i64(&(pair1));
        let mut best: f64 = 1e+30_f64;
        let mut second: f64 = 1e+30_f64;
        let mut best_word: i64 = -1_i64;
        let mut best_bias: f64 = 0.0_f64;
        let mut p0: i64 = maximum(2_i64, low0 - 1_i64);
        let stop0: i64 = minimum(5_i64, low0 + 2_i64);
        let first1: i64 = maximum(2_i64, low1 - 1_i64);
        let stop1: i64 = minimum(5_i64, low1 + 2_i64);
        while p0 <= stop0 {
            let delta0: f64 = pair0 - to_f64(&(p0));
            let error0: f64 = delta0 * delta0;
            let mut p1: i64 = first1;
            while p1 <= stop1 {
                let delta1: f64 = pair1 - to_f64(&(p1));
                let delta2: f64 = pair2 - to_f64(&(((9_i64 - p0) - p1)));
                let pair_error: f64 = (((error0 + (delta1 * delta1)) + (delta2 * delta2)) as f64) / (12.0_f64 as f64);
                if pair_error <= 0.18_f64 {
                    let mut word: i64 = to_i64(&(self._heads[crate::numeric::checked_scratch_index((p0 * 6_i64) + p1)]));
                    while word >= 0_i64 {
                        let pattern: i64 = code93_pattern(word);
                        let difference0: f64 = to_f64(&(self._observed[crate::numeric::checked_scratch_index(0_i64)])) - to_f64(&((pattern & 7_i64)));
                        let difference1: f64 = to_f64(&(self._observed[crate::numeric::checked_scratch_index(1_i64)])) - to_f64(&(((pattern >> 3_i64) & 7_i64)));
                        let difference2: f64 = to_f64(&(self._observed[crate::numeric::checked_scratch_index(2_i64)])) - to_f64(&(((pattern >> 6_i64) & 7_i64)));
                        let difference3: f64 = to_f64(&(self._observed[crate::numeric::checked_scratch_index(3_i64)])) - to_f64(&(((pattern >> 9_i64) & 7_i64)));
                        let difference4: f64 = to_f64(&(self._observed[crate::numeric::checked_scratch_index(4_i64)])) - to_f64(&(((pattern >> 12_i64) & 7_i64)));
                        let difference5: f64 = to_f64(&(self._observed[crate::numeric::checked_scratch_index(5_i64)])) - to_f64(&(((pattern >> 15_i64) & 7_i64)));
                        let mut bias: f64 = 0.0_f64;
                        bias += 1.0_f64 * difference0;
                        bias += (-1.0_f64) * difference1;
                        bias += 1.0_f64 * difference2;
                        bias += (-1.0_f64) * difference3;
                        bias += 1.0_f64 * difference4;
                        bias += (-1.0_f64) * difference5;
                        bias /= 6.0_f64;
                        if !initial {
                            bias = (((6.0_f64 * bias) + (3.0_f64 * reference)) as f64) / (9.0_f64 as f64);
                            if bias < (reference - 0.25_f64) {
                                bias = reference - 0.25_f64;
                            }
                            if bias > (reference + 0.25_f64) {
                                bias = reference + 0.25_f64;
                            }
                        }
                        if (bias >= (-0.75_f64)) && (bias <= 0.75_f64) {
                            let residual0: f64 = difference0 - (1.0_f64 * bias);
                            let residual1: f64 = difference1 - ((-1.0_f64) * bias);
                            let residual2: f64 = difference2 - (1.0_f64 * bias);
                            let residual3: f64 = difference3 - ((-1.0_f64) * bias);
                            let residual4: f64 = difference4 - (1.0_f64 * bias);
                            let residual5: f64 = difference5 - ((-1.0_f64) * bias);
                            if !((residual0 < (-0.8_f64)) || (residual0 > 0.8_f64) || (residual1 < (-0.8_f64)) || (residual1 > 0.8_f64) || (residual2 < (-0.8_f64)) || (residual2 > 0.8_f64) || (residual3 < (-0.8_f64)) || (residual3 > 0.8_f64) || (residual4 < (-0.8_f64)) || (residual4 > 0.8_f64) || (residual5 < (-0.8_f64)) || (residual5 > 0.8_f64)) {
                                let mut cost: f64 = 0.0_f64;
                                if !initial {
                                    cost = (3.0_f64 * (bias - reference)) * (bias - reference);
                                }
                                cost += residual0 * residual0;
                                cost += residual1 * residual1;
                                cost += residual2 * residual2;
                                cost += residual3 * residual3;
                                cost += residual4 * residual4;
                                cost += residual5 * residual5;
                                cost /= 6.0_f64;
                                if cost < best {
                                    second = best;
                                    best = cost;
                                    best_word = word;
                                    best_bias = bias;
                                } else if cost < second {
                                    second = cost;
                                }
                            }
                        }
                        word = to_i64(&(self._next[crate::numeric::checked_scratch_index(word)]));
                    }
                }
                p1 += 1_i64;
            }
            p0 += 1_i64;
        }
        if (best_word < 0_i64) || (best > 0.13_f64) || ((second - best) < 0.05_f64) {
            return false;
        }
        { let __barry_value = best_word; self._word = __barry_value; };
        { let __barry_value = best; self._cost = __barry_value; };
        { let __barry_value = best_bias; self._bias = __barry_value; };
        return true;
    }

    /// Compute the modulo-47 right-to-left weighted sum over `length` codewords, cycling weights 1..=maximum (20 for C, 15 for K).
    pub fn _checksum(&self, length: i64, maximum: i64) -> i64 {
        let mut total: i64 = 0_i64;
        let mut weight: i64 = 1_i64;
        let mut i: i64 = length - 1_i64;
        while i >= 0_i64 {
            total = { let __barry_left: i64 = total + (weight * to_i64(&(self._codes[crate::numeric::checked_scratch_index(i)]))); let __barry_right: i64 = 47_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            weight += 1_i64;
            if weight > maximum {
                weight = 1_i64;
            }
            i -= 1_i64;
        }
        return total;
    }

    /// Render the selected codeword prefix through the format state machine, excluding framing/checksum words.
    /// Reject dangling/illegal control transitions or the output byte limit; successful rendered text is reusable internal scratch.
    pub fn _render(&mut self, length: i64) -> bool {
        let mut result: String = "".to_string();
        let mut byte_count: i64 = 0_i64;
        let mut i: i64 = 0_i64;
        while i < length {
            let word: i64 = to_i64(&(self._codes[crate::numeric::checked_scratch_index(i)]));
            let mut value: i64 = code93_ascii(word);
            if word >= 43_i64 {
                i += 1_i64;
                if i >= length {
                    return false;
                }
                let following: i64 = to_i64(&(self._codes[crate::numeric::checked_scratch_index(i)]));
                if (following < 10_i64) || (following > 35_i64) {
                    return false;
                }
                let letter: i64 = following + 55_i64;
                if word == 43_i64 {
                    value = letter - 64_i64;
                } else if word == 44_i64 {
                    if letter <= 69_i64 {
                        value = letter - 38_i64;
                    } else if letter <= 74_i64 {
                        value = letter - 11_i64;
                    } else if letter <= 79_i64 {
                        value = letter + 16_i64;
                    } else if letter <= 84_i64 {
                        value = letter + 43_i64;
                    } else if letter == 85_i64 {
                        value = 0_i64;
                    } else if letter == 86_i64 {
                        value = 64_i64;
                    } else if letter == 87_i64 {
                        value = 96_i64;
                    } else {
                        value = 127_i64;
                    }
                } else if word == 45_i64 {
                    if letter <= 79_i64 {
                        value = letter - 32_i64;
                    } else if letter == 90_i64 {
                        value = 58_i64;
                    } else {
                        return false;
                    }
                } else if word == 46_i64 {
                    value = letter + 32_i64;
                } else {
                    return false;
                }
            }
            if (value < 0_i64) || (value > 127_i64) {
                return false;
            }
            result.push(char::from_u32(value as u32).unwrap_or('\0'));
            byte_count += 1_i64;
            if byte_count > 256_i64 {
                return false;
            }
            i += 1_i64;
        }
        { let __barry_value = result; self._rendered = __barry_value; };
        return byte_count > 0_i64;
    }

    /// Test the framing pattern and preceding white quiet run; successful fits leave scale/bias scratch for the body walk.
    pub fn _try_start(&mut self, runs: &[f64], start: i64) -> bool {
        let mut module: f64 = 0.0_f64;
        let _i: i64 = 0_i64;
        for i in 0_i64..6_i64 {
            module += (to_f64(&(runs[crate::numeric::checked_scratch_index(start + i)])) as f64) / (9.0_f64 as f64);
        }
        if (module > 0.0_f64) && (((to_f64(&(runs[crate::numeric::checked_scratch_index(start - 1_i64)])) as f64) / (module as f64)) >= 2.5_f64) {
            let pair0: f64 = ((to_f64(&(runs[crate::numeric::checked_scratch_index(start)])) as f64) / (module as f64)) + ((to_f64(&(runs[crate::numeric::checked_scratch_index(start + 1_i64)])) as f64) / (module as f64));
            let pair1: f64 = ((to_f64(&(runs[crate::numeric::checked_scratch_index(start + 2_i64)])) as f64) / (module as f64)) + ((to_f64(&(runs[crate::numeric::checked_scratch_index(start + 3_i64)])) as f64) / (module as f64));
            let pair2: f64 = ((to_f64(&(runs[crate::numeric::checked_scratch_index(start + 4_i64)])) as f64) / (module as f64)) + ((to_f64(&(runs[crate::numeric::checked_scratch_index(start + 5_i64)])) as f64) / (module as f64));
            let delta0: f64 = pair0 - 2.0_f64;
            let delta1: f64 = pair1 - 2.0_f64;
            let delta2: f64 = pair2 - 5.0_f64;
            if (((((delta0 * delta0) + (delta1 * delta1)) + (delta2 * delta2)) as f64) / (12.0_f64 as f64)) > 0.18_f64 {
                return false;
            }
            return ({ let __barry_arg_1 = start; let __barry_arg_2 = 0.0_f64; let __barry_arg_3 = true; self._match(&*runs, __barry_arg_1, __barry_arg_2, __barry_arg_3) } && (self._word == 47_i64));
        }
        return false;
    }

    /// Search black-run positions in steps of two; return the run index, or -1 when no complete start window remains.
    pub fn _next_start(&mut self, runs: &[f64], count: i64, mut start: i64) -> i64 {
        while (start + 31_i64) < count {
            if { let __barry_arg_1 = start; self._try_start(&*runs, __barry_arg_1) } {
                return start;
            }
            start += 2_i64;
        }
        return -1_i64;
    }

    /// Validate the counted prefix before recognition: reject nonpositive or nonfinite widths and any format-specific magnitude limit.
    pub fn _valid_runs(&self, runs: &[f64], count: i64) -> bool {
        let mut i: i64 = 0_i64;
        while i < count {
            let width: f64 = to_f64(&(runs[crate::numeric::checked_scratch_index(i)]));
            if !((width > 0.0_f64) && ((width - width) == 0.0_f64)) {
                return false;
            }
            i += 1_i64;
        }
        return true;
    }

    /// Decode the counted prefix of alternating widths without modifying it. `first_black` gives run-zero polarity.
    /// Reset result sentinels before searching; true means an admitted complete body. Published run endpoints are inclusive;
    /// -1 means no accepted body. Text belongs to this decoder and may be replaced on its next call.
    pub fn decode_runs(&mut self, runs: &[f64], count: i64, first_black: bool) -> bool {
        { let __barry_value = "".to_string(); self.text = __barry_value; };
        { let __barry_value = "CODE_93".to_string(); self.symbology = __barry_value; };
        { let __barry_value = -1_i64; self.start_run = __barry_value; };
        { let __barry_value = -1_i64; self.end_run = __barry_value; };
        { let __barry_value = 1e+30_f64; self.error = __barry_value; };
        { let __barry_value = 0_i64; self.total_modules = __barry_value; };
        { let __barry_value = "".to_string(); self._rendered = __barry_value; };
        if (count < 33_i64) || (count > 801_i64) || (count > (runs.len() as i64)) {
            return false;
        }
        if !{ let __barry_arg_1 = count; self._valid_runs(&*runs, __barry_arg_1) } {
            return false;
        }
        let mut start: i64 = 1_i64;
        if first_black {
            start = 2_i64;
        }
        while (start + 31_i64) < count {
            start = { let __barry_arg_1 = count; let __barry_arg_2 = start; self._next_start(&*runs, __barry_arg_1, __barry_arg_2) };
            if start < 0_i64 {
                break;
            }
            let start_module: f64 = self._module;
            let reference: f64 = self._bias;
            let mut previous_module: f64 = start_module;
            let mut cost: f64 = self._cost;
            let mut position: i64 = start + 6_i64;
            let mut length: i64 = 0_i64;
            let mut valid: bool = true;
            let mut stopped: bool = false;
            let mut stop_end: i64 = -1_i64;
            while valid && ((position + 5_i64) < count) {
                if !{ let __barry_arg_1 = position; let __barry_arg_2 = reference; let __barry_arg_3 = false; self._match(&*runs, __barry_arg_1, __barry_arg_2, __barry_arg_3) } {
                    valid = false;
                } else if (((self._module as f64) / (start_module as f64)) < 0.5_f64) || (((self._module as f64) / (start_module as f64)) > 2.0_f64) || (((self._module as f64) / (previous_module as f64)) < 0.65_f64) || (((self._module as f64) / (previous_module as f64)) > 1.55_f64) {
                    valid = false;
                } else {
                    let word: i64 = self._word;
                    cost += self._cost;
                    previous_module = self._module;
                    if word == 47_i64 {
                        if (position + 7_i64) < count {
                            let residual: f64 = (((to_f64(&(runs[crate::numeric::checked_scratch_index(position + 6_i64)])) as f64) / (self._module as f64)) - 1.0_f64) - self._bias;
                            if ((residual).abs() <= 0.65_f64) && (((to_f64(&(runs[crate::numeric::checked_scratch_index(position + 7_i64)])) as f64) / (self._module as f64)) >= 2.5_f64) {
                                cost += ((residual * residual) as f64) / (7.0_f64 as f64);
                                stopped = true;
                                stop_end = position + 6_i64;
                            }
                        }
                        valid = false;
                    } else if length >= 122_i64 {
                        valid = false;
                    } else {
                        { let __barry_value = word; let __barry_index = crate::numeric::checked_scratch_index(length); self._codes[__barry_index] = __barry_value; };
                        length += 1_i64;
                        position += 6_i64;
                    }
                }
            }
            // C covers data; K covers data plus C with a different weight cycle.
            // Only then may shift-pair rendering interpret the selected words.
            if stopped && (length >= 3_i64) {
                let data_length: i64 = length - 2_i64;
                if (self._checksum(data_length, 20_i64) == to_i64(&(self._codes[crate::numeric::checked_scratch_index(data_length)]))) && (self._checksum(data_length + 1_i64, 15_i64) == to_i64(&(self._codes[crate::numeric::checked_scratch_index(data_length + 1_i64)]))) && self._render(data_length) {
                    let average: f64 = (cost as f64) / (to_f64(&((length + 2_i64))) as f64);
                    if average < self.error {
                        { let __barry_value = self._rendered.clone(); self.text = __barry_value; };
                        { let __barry_value = start; self.start_run = __barry_value; };
                        { let __barry_value = stop_end; self.end_run = __barry_value; };
                        { let __barry_value = average; self.error = __barry_value; };
                        { let __barry_value = (9_i64 * (length + 2_i64)) + 1_i64; self.total_modules = __barry_value; };
                    }
                }
            }
            start += 2_i64;
        }
        return self.start_run >= 0_i64;
    }
}
