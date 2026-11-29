// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT AND Apache-2.0
// Copyright (c) 2026 Barry contributors.
//! Code128 run-width recognition and A/B/C rendering. Six alternating widths form an
//! 11-module word; the stop adds a final bar. Pair-sum buckets narrow the template search
//! before fitting alternating ink bias and enforcing local ambiguity separation. Checksums
//! validate physically selected words, rather than searching arbitrary replacements.
//! Decoder-internal code/observation buffers are allocated at construction and reused.

// One-time import of authenticated adapted Rust; recognition arithmetic preserved.
use crate::algorithm::*;

/// Return six packed 3-bit run widths for code 0..=106; out-of-range codes return zero. The stop tail is checked separately.
pub fn code128_pattern(code: i64) -> i64 {
    if (code < 0_i64) || (code > 106_i64) {
        return 0_i64;
    }
    if code < 53_i64 {
        if code < 26_i64 {
            if code < 13_i64 {
                if code < 6_i64 {
                    if code < 3_i64 {
                        if code < 1_i64 {
                            return 74890_i64;
                        }
                        if code < 2_i64 {
                            return 74386_i64;
                        }
                        return 42130_i64;
                    }
                    if code < 4_i64 {
                        return 107601_i64;
                    }
                    if code < 5_i64 {
                        return 75345_i64;
                    }
                    return 74841_i64;
                }
                if code < 9_i64 {
                    if code < 7_i64 {
                        return 103569_i64;
                    }
                    if code < 8_i64 {
                        return 71313_i64;
                    }
                    return 70809_i64;
                }
                if code < 11_i64 {
                    if code < 10_i64 {
                        return 103506_i64;
                    }
                    return 71250_i64;
                }
                if code < 12_i64 {
                    return 70746_i64;
                }
                return 78985_i64;
            }
            if code < 19_i64 {
                if code < 16_i64 {
                    if code < 14_i64 {
                        return 78481_i64;
                    }
                    if code < 15_i64 {
                        return 46225_i64;
                    }
                    return 74953_i64;
                }
                if code < 17_i64 {
                    return 74449_i64;
                }
                if code < 18_i64 {
                    return 42193_i64;
                }
                return 38098_i64;
            }
            if code < 22_i64 {
                if code < 20_i64 {
                    return 78418_i64;
                }
                if code < 21_i64 {
                    return 46162_i64;
                }
                return 70858_i64;
            }
            if code < 24_i64 {
                if code < 23_i64 {
                    return 70354_i64;
                }
                return 45707_i64;
            }
            if code < 25_i64 {
                return 74827_i64;
            }
            return 74323_i64;
        }
        if code < 39_i64 {
            if code < 32_i64 {
                if code < 29_i64 {
                    if code < 27_i64 {
                        return 42067_i64;
                    }
                    if code < 28_i64 {
                        return 70795_i64;
                    }
                    return 70291_i64;
                }
                if code < 30_i64 {
                    return 38035_i64;
                }
                if code < 31_i64 {
                    return 107146_i64;
                }
                return 42634_i64;
            }
            if code < 35_i64 {
                if code < 33_i64 {
                    return 41626_i64;
                }
                if code < 34_i64 {
                    return 108105_i64;
                }
                return 107097_i64;
            }
            if code < 37_i64 {
                if code < 36_i64 {
                    return 42585_i64;
                }
                return 104073_i64;
            }
            if code < 38_i64 {
                return 103065_i64;
            }
            return 38553_i64;
        }
        if code < 46_i64 {
            if code < 42_i64 {
                if code < 40_i64 {
                    return 104010_i64;
                }
                if code < 41_i64 {
                    return 103002_i64;
                }
                return 38490_i64;
            }
            if code < 44_i64 {
                if code < 43_i64 {
                    return 111241_i64;
                }
                return 46729_i64;
            }
            if code < 45_i64 {
                return 45721_i64;
            }
            return 107209_i64;
        }
        if code < 49_i64 {
            if code < 47_i64 {
                return 42697_i64;
            }
            if code < 48_i64 {
                return 41689_i64;
            }
            return 41675_i64;
        }
        if code < 51_i64 {
            if code < 50_i64 {
                return 46666_i64;
            }
            return 45658_i64;
        }
        if code < 52_i64 {
            return 103114_i64;
        }
        return 38602_i64;
    }
    if code < 80_i64 {
        if code < 66_i64 {
            if code < 59_i64 {
                if code < 56_i64 {
                    if code < 54_i64 {
                        return 45770_i64;
                    }
                    if code < 55_i64 {
                        return 107083_i64;
                    }
                    return 42571_i64;
                }
                if code < 57_i64 {
                    return 41563_i64;
                }
                if code < 58_i64 {
                    return 103051_i64;
                }
                return 38539_i64;
            }
            if code < 62_i64 {
                if code < 60_i64 {
                    return 37531_i64;
                }
                if code < 61_i64 {
                    return 37643_i64;
                }
                return 38994_i64;
            }
            if code < 64_i64 {
                if code < 63_i64 {
                    return 37468_i64;
                }
                return 140361_i64;
            }
            if code < 65_i64 {
                return 75849_i64;
            }
            return 139857_i64;
        }
        if code < 73_i64 {
            if code < 69_i64 {
                if code < 67_i64 {
                    return 43089_i64;
                }
                if code < 68_i64 {
                    return 74337_i64;
                }
                return 42081_i64;
            }
            if code < 71_i64 {
                if code < 70_i64 {
                    return 136329_i64;
                }
                return 71817_i64;
            }
            if code < 72_i64 {
                return 135825_i64;
            }
            return 39057_i64;
        }
        if code < 76_i64 {
            if code < 74_i64 {
                return 70305_i64;
            }
            if code < 75_i64 {
                return 38049_i64;
            }
            return 37986_i64;
        }
        if code < 78_i64 {
            if code < 77_i64 {
                return 135762_i64;
            }
            return 37580_i64;
        }
        if code < 79_i64 {
            return 70242_i64;
        }
        return 37657_i64;
    }
    if code < 93_i64 {
        if code < 86_i64 {
            if code < 83_i64 {
                if code < 81_i64 {
                    return 83017_i64;
                }
                if code < 82_i64 {
                    return 82513_i64;
                }
                return 50257_i64;
            }
            if code < 84_i64 {
                return 70921_i64;
            }
            if code < 85_i64 {
                return 70417_i64;
            }
            return 38161_i64;
        }
        if code < 89_i64 {
            if code < 87_i64 {
                return 70732_i64;
            }
            if code < 88_i64 {
                return 70228_i64;
            }
            return 37972_i64;
        }
        if code < 91_i64 {
            if code < 90_i64 {
                return 49802_i64;
            }
            return 41738_i64;
        }
        if code < 92_i64 {
            return 41612_i64;
        }
        return 115273_i64;
    }
    if code < 100_i64 {
        if code < 96_i64 {
            if code < 94_i64 {
                return 50761_i64;
            }
            if code < 95_i64 {
                return 49753_i64;
            }
            return 103177_i64;
        }
        if code < 98_i64 {
            if code < 97_i64 {
                return 38665_i64;
            }
            return 102988_i64;
        }
        if code < 99_i64 {
            return 38476_i64;
        }
        return 49865_i64;
    }
    if code < 103_i64 {
        if code < 101_i64 {
            return 45833_i64;
        }
        if code < 102_i64 {
            return 49739_i64;
        }
        return 45644_i64;
    }
    if code < 105_i64 {
        if code < 104_i64 {
            return 71754_i64;
        }
        return 136266_i64;
    }
    if code < 106_i64 {
        return 78922_i64;
    }
    return 37594_i64;
}

/// Reusable Code128Decoder state. Scratch belongs to this owner and is overwritten between calls;
/// result fields must be consumed only after the corresponding recognition/refinement succeeds.
#[derive(Debug)]
pub struct Code128Decoder {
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

impl Code128Decoder {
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
        '__ctor_3: {
            __field_text = "".to_string();
            __field_symbology = "CODE_128".to_string();
            __field_start_run = -1_i64;
            __field_end_run = -1_i64;
            __field_error = 1e+30_f64;
            __field_total_modules = 0_i64;
            __field__heads = crate::buffers::filled_i64(-1_i64, usize::try_from(81_i64).expect("negative capacity"));
            __field__next = crate::buffers::filled_i64(-1_i64, usize::try_from(107_i64).expect("negative capacity"));
            __field__codes = crate::buffers::filled_i64(0_i64, usize::try_from(129_i64).expect("negative capacity"));
            __field__observed = crate::buffers::filled_f64(0.0_f64, usize::try_from(6_i64).expect("negative capacity"));
            __field__word = -1_i64;
            __field__cost = 1e+30_f64;
            __field__module = 0.0_f64;
            __field__bias = 0.0_f64;
            __field__rendered = "".to_string();
            let mut word: i64 = 0_i64;
            while word < 107_i64 {
                let pattern: i64 = code128_pattern(word);
                let pair0: i64 = (pattern & 7_i64) + ((pattern >> 3_i64) & 7_i64);
                let pair1: i64 = ((pattern >> 6_i64) & 7_i64) + ((pattern >> 9_i64) & 7_i64);
                let bucket: i64 = (pair0 * 9_i64) + pair1;
                { let __barry_value = to_i64(&(__field__heads[crate::numeric::checked_scratch_index(bucket)])); let __barry_index = crate::numeric::checked_scratch_index(word); __field__next[__barry_index] = __barry_value; };
                { let __barry_value = word; let __barry_index = crate::numeric::checked_scratch_index(bucket); __field__heads[__barry_index] = __barry_value; };
                word += 1_i64;
            }
        }
        Code128Decoder {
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
        let mut total: f64 = 0.0_f64;
        let mut i: i64 = 0_i64;
        for i in 0_i64..6_i64 {
            total += to_f64(&(runs[crate::numeric::checked_scratch_index(start + i)]));
        }
        let module: f64 = (total as f64) / (11.0_f64 as f64);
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
        let stop0: i64 = minimum(8_i64, low0 + 2_i64);
        let first1: i64 = maximum(2_i64, low1 - 1_i64);
        let stop1: i64 = minimum(8_i64, low1 + 2_i64);
        while p0 <= stop0 {
            let delta0: f64 = pair0 - to_f64(&(p0));
            let error0: f64 = delta0 * delta0;
            let mut p1: i64 = first1;
            while p1 <= stop1 {
                let delta1: f64 = pair1 - to_f64(&(p1));
                let delta2: f64 = pair2 - to_f64(&(((11_i64 - p0) - p1)));
                let pair_error: f64 = (((error0 + (delta1 * delta1)) + (delta2 * delta2)) as f64) / (12.0_f64 as f64);
                if pair_error <= 0.18_f64 {
                    let mut word: i64 = to_i64(&(self._heads[crate::numeric::checked_scratch_index((p0 * 9_i64) + p1)]));
                    while word >= 0_i64 {
                        let pattern: i64 = code128_pattern(word);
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

    /// Render the selected codeword prefix through the format state machine, excluding framing/checksum words.
    /// Reject dangling/illegal control transitions or the output byte limit; successful rendered text is reusable internal scratch.
    pub fn _render(&mut self, start_word: i64, length: i64) -> bool {
        let mut code_set: i64 = start_word - 103_i64;
        let mut upper: bool = false;
        let mut upper_shift: bool = false;
        let mut shifted: bool = false;
        let mut result: String = "".to_string();
        let mut byte_count: i64 = 0_i64;
        let mut i: i64 = 0_i64;
        while i < length {
            let word: i64 = to_i64(&(self._codes[crate::numeric::checked_scratch_index(i)]));
            let mut active: i64 = code_set;
            if shifted {
                active = 1_i64 - code_set;
                shifted = false;
                if word > 95_i64 {
                    return false;
                }
            }
            if active == 2_i64 {
                if word < 100_i64 {
                    result.push(char::from_u32((48 + word / 10) as u32).unwrap_or('\0'));
                    result.push(char::from_u32((48 + word % 10) as u32).unwrap_or('\0'));
                    byte_count += 2_i64;
                } else if word == 100_i64 {
                    code_set = 1_i64;
                } else if word == 101_i64 {
                    code_set = 0_i64;
                } else if word == 102_i64 {
                    if i != 0_i64 {
                        result.push('\u{1d}');
                        byte_count += 1_i64;
                    }
                } else {
                    return false;
                }
            } else if word < 96_i64 {
                let mut value: i64 = word + 32_i64;
                if (active == 0_i64) && (word >= 64_i64) {
                    value = word - 64_i64;
                }
                let mut extended: bool = upper;
                if upper_shift {
                    extended = !extended;
                }
                upper_shift = false;
                if extended {
                    value += 128_i64;
                }
                result.push(char::from_u32(value as u32).unwrap_or('\0'));
                byte_count += 1_i64;
                if value >= 128_i64 {
                    byte_count += 1_i64;
                }
            } else if (word == 96_i64) || (word == 97_i64) {
                // pass
            } else if word == 98_i64 {
                shifted = true;
            } else if word == 99_i64 {
                code_set = 2_i64;
            } else if ((active == 0_i64) && (word == 101_i64)) || ((active == 1_i64) && (word == 100_i64)) {
                if upper_shift {
                    upper = !upper;
                    upper_shift = false;
                } else {
                    upper_shift = true;
                }
            } else if word == 100_i64 {
                code_set = 1_i64;
            } else if word == 101_i64 {
                code_set = 0_i64;
            } else if word == 102_i64 {
                if i != 0_i64 {
                    result.push('\u{1d}');
                    byte_count += 1_i64;
                }
            } else {
                return false;
            }
            if byte_count > 256_i64 {
                return false;
            }
            i += 1_i64;
        }
        if shifted || upper_shift {
            return false;
        }
        { let __barry_value = result; self._rendered = __barry_value; };
        return true;
    }

    /// Test the framing pattern and preceding white quiet run; successful fits leave scale/bias scratch for the body walk.
    pub fn _try_start(&mut self, runs: &[f64], start: i64) -> bool {
        let window: f64 = ((((to_f64(&(runs[crate::numeric::checked_scratch_index(start)])) + to_f64(&(runs[crate::numeric::checked_scratch_index(start + 1_i64)]))) + to_f64(&(runs[crate::numeric::checked_scratch_index(start + 2_i64)]))) + to_f64(&(runs[crate::numeric::checked_scratch_index(start + 3_i64)]))) + to_f64(&(runs[crate::numeric::checked_scratch_index(start + 4_i64)]))) + to_f64(&(runs[crate::numeric::checked_scratch_index(start + 5_i64)]));
        if (to_f64(&(runs[crate::numeric::checked_scratch_index(start - 1_i64)])) * 11.0_f64) < (2.5_f64 * window) {
            return false;
        }
        let module: f64 = (window as f64) / (11.0_f64 as f64);
        if module <= 0.0_f64 {
            return false;
        }
        let pair0: f64 = ((to_f64(&(runs[crate::numeric::checked_scratch_index(start)])) as f64) / (module as f64)) + ((to_f64(&(runs[crate::numeric::checked_scratch_index(start + 1_i64)])) as f64) / (module as f64));
        let pair1: f64 = ((to_f64(&(runs[crate::numeric::checked_scratch_index(start + 2_i64)])) as f64) / (module as f64)) + ((to_f64(&(runs[crate::numeric::checked_scratch_index(start + 3_i64)])) as f64) / (module as f64));
        let pair2: f64 = ((to_f64(&(runs[crate::numeric::checked_scratch_index(start + 4_i64)])) as f64) / (module as f64)) + ((to_f64(&(runs[crate::numeric::checked_scratch_index(start + 5_i64)])) as f64) / (module as f64));
        let delta0: f64 = pair0 - 3.0_f64;
        let mut delta1: f64 = pair1 - 3.0_f64;
        let mut delta2: f64 = pair2 - 5.0_f64;
        let mut possible: bool = (((((delta0 * delta0) + (delta1 * delta1)) + (delta2 * delta2)) as f64) / (12.0_f64 as f64)) <= 0.18_f64;
        if !possible {
            delta1 = pair1 - 5.0_f64;
            delta2 = pair2 - 3.0_f64;
            possible = (((((delta0 * delta0) + (delta1 * delta1)) + (delta2 * delta2)) as f64) / (12.0_f64 as f64)) <= 0.18_f64;
        }
        if !possible {
            return false;
        }
        return ({ let __barry_arg_1 = start; let __barry_arg_2 = 0.0_f64; let __barry_arg_3 = true; self._match(&*runs, __barry_arg_1, __barry_arg_2, __barry_arg_3) } && (self._word >= 103_i64) && (self._word <= 105_i64));
    }

    /// Search black-run positions in steps of two; return the run index, or -1 when no complete start window remains.
    pub fn _next_start(&mut self, runs: &[f64], count: i64, mut start: i64) -> i64 {
        while (start + 19_i64) < count {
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
            if !((to_f64(&(runs[crate::numeric::checked_scratch_index(i)])) > 0.0_f64) && (to_f64(&(runs[crate::numeric::checked_scratch_index(i)])) < 1e+30_f64)) {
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
        { let __barry_value = -1_i64; self.start_run = __barry_value; };
        { let __barry_value = -1_i64; self.end_run = __barry_value; };
        { let __barry_value = 1e+30_f64; self.error = __barry_value; };
        { let __barry_value = 0_i64; self.total_modules = __barry_value; };
        { let __barry_value = "".to_string(); self._rendered = __barry_value; };
        if (count < 20_i64) || (count > (runs.len() as i64)) {
            return false;
        }
        if !{ let __barry_arg_1 = count; self._valid_runs(&*runs, __barry_arg_1) } {
            return false;
        }
        let mut start: i64 = 1_i64;
        if first_black {
            start = 2_i64;
        }
        while (start + 19_i64) < count {
            start = { let __barry_arg_1 = count; let __barry_arg_2 = start; self._next_start(&*runs, __barry_arg_1, __barry_arg_2) };
            if start < 0_i64 {
                break;
            }
            let start_word: i64 = self._word;
            let start_module: f64 = self._module;
            let reference: f64 = self._bias;
            let mut cost: f64 = self._cost;
            let mut previous_module: f64 = start_module;
            let mut position: i64 = start + 6_i64;
            let mut length: i64 = 0_i64;
            let mut valid: bool = to_f64(&(runs[crate::numeric::checked_scratch_index(start - 1_i64)])) >= (2.5_f64 * start_module);
            let mut stopped: bool = false;
            let mut stop_end: i64 = -1_i64;
            while valid && ((position + 5_i64) < count) {
                if !{ let __barry_arg_1 = position; let __barry_arg_2 = reference; let __barry_arg_3 = false; self._match(&*runs, __barry_arg_1, __barry_arg_2, __barry_arg_3) } {
                    valid = false;
                } else if (self._module < (start_module * 0.5_f64)) || (self._module > (start_module * 2.0_f64)) || (self._module < (previous_module * 0.65_f64)) || (self._module > (previous_module * 1.55_f64)) {
                    valid = false;
                } else {
                    let word: i64 = self._word;
                    cost += self._cost;
                    previous_module = self._module;
                    if word == 106_i64 {
                        if (position + 7_i64) < count {
                            let final_residual: f64 = (((to_f64(&(runs[crate::numeric::checked_scratch_index(position + 6_i64)])) as f64) / (self._module as f64)) - 2.0_f64) - self._bias;
                            if ((final_residual).abs() <= 0.8_f64) && (to_f64(&(runs[crate::numeric::checked_scratch_index(position + 7_i64)])) >= (2.5_f64 * self._module)) {
                                cost += ((final_residual * final_residual) as f64) / (7.0_f64 as f64);
                                stopped = true;
                                stop_end = position + 6_i64;
                            }
                        }
                        valid = false;
                    } else if (word >= 103_i64) || (length >= 129_i64) {
                        valid = false;
                    } else {
                        { let __barry_value = word; let __barry_index = crate::numeric::checked_scratch_index(length); self._codes[__barry_index] = __barry_value; };
                        length += 1_i64;
                        position += 6_i64;
                    }
                }
            }
            // Physical word selection and the terminal bar/quiet must succeed first.
            // The modulo-103 checksum validates that sequence; it does not repair it.
            if stopped && (length >= 1_i64) {
                let mut checksum: i64 = start_word;
                let mut i = 0_i64;
                while i < (length - 1_i64) {
                    checksum = { let __barry_left: i64 = checksum + ((i + 1_i64) * to_i64(&(self._codes[crate::numeric::checked_scratch_index(i)]))); let __barry_right: i64 = 103_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
                    i += 1_i64;
                }
                if (checksum == to_i64(&(self._codes[crate::numeric::checked_scratch_index(length - 1_i64)]))) && self._render(start_word, length - 1_i64) {
                    let average: f64 = (cost as f64) / (to_f64(&((length + 2_i64))) as f64);
                    if average < self.error {
                        { let __barry_value = self._rendered.clone(); self.text = __barry_value; };
                        { let __barry_value = start; self.start_run = __barry_value; };
                        { let __barry_value = stop_end; self.end_run = __barry_value; };
                        { let __barry_value = average; self.error = __barry_value; };
                        { let __barry_value = (11_i64 * (length + 1_i64)) + 13_i64; self.total_modules = __barry_value; };
                    }
                }
            }
            start += 2_i64;
        }
        return self.start_run >= 0_i64;
    }
}
