// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT AND Apache-2.0
// Copyright (c) 2026 Barry contributors.
//! Literal Code39 recognition from alternating positive run widths. Each nine-element
//! word is fitted through cumulative edges to a narrow width, wide ratio, and ink bias;
//! inter-character white gaps and outer quiet runs remain separate physical evidence.
//! The asterisk is framing, not payload. No optional checksum or full-ASCII expansion
//! is imposed here. Fixed code scratch is reused and accepted text is retained until the next call.

// One-time import of authenticated adapted Rust; recognition arithmetic preserved.
use crate::algorithm::*;

/// Return the nine-element wide/narrow bit mask for code 0..=43 (43 is framing); invalid codes return zero.
pub fn code39_pattern(code: i64) -> i64 {
    if (code < 0_i64) || (code > 43_i64) {
        return 0_i64;
    }
    if code < 11_i64 {
        if code == 0_i64 {
            return 52_i64;
        }
        if code == 1_i64 {
            return 289_i64;
        }
        if code == 2_i64 {
            return 97_i64;
        }
        if code == 3_i64 {
            return 352_i64;
        }
        if code == 4_i64 {
            return 49_i64;
        }
        if code == 5_i64 {
            return 304_i64;
        }
        if code == 6_i64 {
            return 112_i64;
        }
        if code == 7_i64 {
            return 37_i64;
        }
        if code == 8_i64 {
            return 292_i64;
        }
        if code == 9_i64 {
            return 100_i64;
        }
        return 265_i64;
    }
    if code < 22_i64 {
        if code == 11_i64 {
            return 73_i64;
        }
        if code == 12_i64 {
            return 328_i64;
        }
        if code == 13_i64 {
            return 25_i64;
        }
        if code == 14_i64 {
            return 280_i64;
        }
        if code == 15_i64 {
            return 88_i64;
        }
        if code == 16_i64 {
            return 13_i64;
        }
        if code == 17_i64 {
            return 268_i64;
        }
        if code == 18_i64 {
            return 76_i64;
        }
        if code == 19_i64 {
            return 28_i64;
        }
        if code == 20_i64 {
            return 259_i64;
        }
        return 67_i64;
    }
    if code < 33_i64 {
        if code == 22_i64 {
            return 322_i64;
        }
        if code == 23_i64 {
            return 19_i64;
        }
        if code == 24_i64 {
            return 274_i64;
        }
        if code == 25_i64 {
            return 82_i64;
        }
        if code == 26_i64 {
            return 7_i64;
        }
        if code == 27_i64 {
            return 262_i64;
        }
        if code == 28_i64 {
            return 70_i64;
        }
        if code == 29_i64 {
            return 22_i64;
        }
        if code == 30_i64 {
            return 385_i64;
        }
        if code == 31_i64 {
            return 193_i64;
        }
        return 448_i64;
    }
    if code == 33_i64 {
        return 145_i64;
    }
    if code == 34_i64 {
        return 400_i64;
    }
    if code == 35_i64 {
        return 208_i64;
    }
    if code == 36_i64 {
        return 133_i64;
    }
    if code == 37_i64 {
        return 388_i64;
    }
    if code == 38_i64 {
        return 196_i64;
    }
    if code == 39_i64 {
        return 168_i64;
    }
    if code == 40_i64 {
        return 162_i64;
    }
    if code == 41_i64 {
        return 138_i64;
    }
    if code == 42_i64 {
        return 42_i64;
    }
    return 148_i64;
}

/// Return the static literal character for payload code 0..42; framing/invalid codes return empty text.
pub fn code39_character(code: i64) -> &'static str {
    const CHARACTERS: &str = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-. $/+%";
    if !(0..43).contains(&code) {
        return "";
    }
    &CHARACTERS[code as usize..code as usize + 1]
}

/// Return the precomputed template exclusion bitset for an ordered same-color element pair; unlisted pairs return zero.
pub fn barry_core__code39_inversion_mask(pair: i64) -> i64 {
    if pair < 42_i64 {
        if pair < 22_i64 {
            if pair < 12_i64 {
                if pair < 6_i64 {
                    if pair < 4_i64 {
                        if pair == 2_i64 {
                            return 311689513540_i64;
                        }
                    } else if pair == 4_i64 {
                        return 8839622074449_i64;
                    }
                } else if pair < 8_i64 {
                    if pair == 6_i64 {
                        return 9140563673729_i64;
                    }
                } else if pair == 8_i64 {
                    return 79534565524_i64;
                }
            } else if pair < 16_i64 {
                if pair < 14_i64 {
                    if pair == 12_i64 {
                        return 4398046512127_i64;
                    }
                } else if pair == 14_i64 {
                    return 4398047558656_i64;
                }
            } else if pair < 18_i64 {
                if pair == 16_i64 {
                    return 4399119204352_i64;
                }
            } else if pair == 18_i64 {
                return 155844756770_i64;
            }
        } else if pair < 32_i64 {
            if pair < 26_i64 {
                if pair < 24_i64 {
                    if pair == 22_i64 {
                        return 8822425411633_i64;
                    }
                } else if pair == 24_i64 {
                    return 9002990371201_i64;
                }
            } else if pair < 28_i64 {
                if pair == 26_i64 {
                    return 78459774098_i64;
                }
            } else if pair == 28_i64 {
                return 11543798349824_i64;
            }
        } else if pair < 36_i64 {
            if pair < 34_i64 {
                if pair == 32_i64 {
                    return 2199024303104_i64;
                }
            } else if pair == 34_i64 {
                return 2200095948800_i64;
            }
        } else if pair < 38_i64 {
            if pair == 36_i64 {
                return 142947259658_i64;
            }
        } else if pair == 38_i64 {
            return 281595353612_i64;
        }
    } else if pair < 62_i64 {
        if pair < 52_i64 {
            if pair < 46_i64 {
                if pair < 44_i64 {
                    if pair == 42_i64 {
                        return 481506558848_i64;
                    }
                } else if pair == 44_i64 {
                    return 72011025542_i64;
                }
            } else if pair < 48_i64 {
                if pair == 46_i64 {
                    return 10444286722048_i64;
                }
            } else if pair == 48_i64 {
                return 1099511628799_i64;
            }
        } else if pair < 56_i64 {
            if pair < 54_i64 {
                if pair == 52_i64 {
                    return 1100584321024_i64;
                }
            } else if pair == 54_i64 {
                return 22570619946_i64;
            }
        } else if pair < 58_i64 {
            if pair == 56_i64 {
                return 40842074188_i64;
            }
        } else if pair == 58_i64 {
            return 60188319856_i64;
        }
    } else if pair < 72_i64 {
        if pair < 66_i64 {
            if pair < 64_i64 {
                if pair == 62_i64 {
                    return 11822705686_i64;
                }
            } else if pair == 64_i64 {
                return 9894530908160_i64;
            }
        } else if pair < 68_i64 {
            if pair == 66_i64 {
                return 549755814911_i64;
            }
        } else if pair == 68_i64 {
            return 549756861440_i64;
        }
    } else if pair < 76_i64 {
        if pair < 74_i64 {
            if pair == 72_i64 {
                return 159069131048_i64;
            }
        } else if pair == 74_i64 {
            return 313839096392_i64;
        }
    } else if pair < 78_i64 {
        if pair == 76_i64 {
            return 8848220405857_i64;
        }
    } else if pair == 78_i64 {
        return 9209350324993_i64;
    }
    return 0_i64;
}

/// Reusable Code39Decoder state. Scratch belongs to this owner and is overwritten between calls;
/// result fields must be consumed only after the corresponding recognition/refinement succeeds.
#[derive(Debug)]
pub struct Code39Decoder {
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
    /// Reusable selected codeword sequence; only the current length is meaningful.
    pub _codes: crate::buffers::I64Buffer,
    /// Reusable local run observations in the matcher's normalized width units.
    pub _observed: crate::buffers::F64Buffer,
    /// Last successfully fitted codeword index; scratch, not a committed payload.
    pub _word: i64,
    /// Dimensionless local match cost, meaningful after successful matching.
    pub _cost: f64,
    /// Fitted narrow width in the input run-width unit.
    pub _narrow: f64,
    /// Dimensionless fitted wide-to-narrow ratio.
    pub _ratio: f64,
    /// Alternating black/white ink bias relative to local narrow/module width.
    pub _bias: f64,
}

impl Code39Decoder {
    /// Construct the owner and allocate its bounded reusable scratch; no input is retained.
    pub fn new() -> Self {
        let mut __field_text = String::new();
        let mut __field_symbology = String::new();
        let mut __field_start_run = 0;
        let mut __field_end_run = 0;
        let mut __field_error = 0.0;
        let mut __field_total_modules = 0;
        let mut __field__codes: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field__observed: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field__word = 0;
        let mut __field__cost = 0.0;
        let mut __field__narrow = 0.0;
        let mut __field__ratio = 0.0;
        let mut __field__bias = 0.0;
        '__ctor_4: {
            __field_text = "".to_string();
            __field_symbology = "CODE_39".to_string();
            __field_start_run = -1_i64;
            __field_end_run = -1_i64;
            __field_error = 1e+30_f64;
            __field_total_modules = 0_i64;
            __field__codes = crate::buffers::filled_i64(0_i64, usize::try_from(64_i64).expect("negative capacity"));
            __field__observed = crate::buffers::filled_f64(0.0_f64, usize::try_from(9_i64).expect("negative capacity"));
            __field__word = -1_i64;
            __field__cost = 1e+30_f64;
            __field__narrow = 0.0_f64;
            __field__ratio = 0.0_f64;
            __field__bias = 0.0_f64;
        }
        Code39Decoder {
            text: __field_text,
            symbology: __field_symbology,
            start_run: __field_start_run,
            end_run: __field_end_run,
            error: __field_error,
            total_modules: __field_total_modules,
            _codes: __field__codes,
            _observed: __field__observed,
            _word: __field__word,
            _cost: __field__cost,
            _narrow: __field__narrow,
            _ratio: __field__ratio,
            _bias: __field__bias,
        }
    }

    /// Prune templates whose same-color width ordering contradicts the observed normalized elements, retaining floating-point tolerance.
    pub fn _allowed_templates(&self, total: f64) -> i64 {
        let mut allowed: i64 = 17592186044415_i64;
        let inversion_bound: f64 = ((total as f64) / (10.2_f64 as f64)) + ((1.0_f64 + total) * 2.2737367544323206e-13_f64);
        let minimum: f64 = { let __barry_extreme_0: f64 = to_f64(&(self._observed[crate::numeric::checked_scratch_index(0_i64)])); let __barry_extreme_1: f64 = to_f64(&(self._observed[crate::numeric::checked_scratch_index(1_i64)])); let __barry_extreme_2: f64 = to_f64(&(self._observed[crate::numeric::checked_scratch_index(2_i64)])); let __barry_extreme_3: f64 = to_f64(&(self._observed[crate::numeric::checked_scratch_index(3_i64)])); let __barry_extreme_4: f64 = to_f64(&(self._observed[crate::numeric::checked_scratch_index(4_i64)])); let __barry_extreme_5: f64 = to_f64(&(self._observed[crate::numeric::checked_scratch_index(5_i64)])); let __barry_extreme_6: f64 = to_f64(&(self._observed[crate::numeric::checked_scratch_index(6_i64)])); let __barry_extreme_7: f64 = to_f64(&(self._observed[crate::numeric::checked_scratch_index(7_i64)])); let __barry_extreme_8: f64 = to_f64(&(self._observed[crate::numeric::checked_scratch_index(8_i64)])); let mut __barry_extreme = __barry_extreme_0; if __barry_extreme_1 < __barry_extreme { __barry_extreme = __barry_extreme_1; } if __barry_extreme_2 < __barry_extreme { __barry_extreme = __barry_extreme_2; } if __barry_extreme_3 < __barry_extreme { __barry_extreme = __barry_extreme_3; } if __barry_extreme_4 < __barry_extreme { __barry_extreme = __barry_extreme_4; } if __barry_extreme_5 < __barry_extreme { __barry_extreme = __barry_extreme_5; } if __barry_extreme_6 < __barry_extreme { __barry_extreme = __barry_extreme_6; } if __barry_extreme_7 < __barry_extreme { __barry_extreme = __barry_extreme_7; } if __barry_extreme_8 < __barry_extreme { __barry_extreme = __barry_extreme_8; } __barry_extreme };
        if (1.0_f64 - minimum) > inversion_bound {
            for high in 0_i64..9_i64 {
                for low in ((high + 2_i64)..9_i64).step_by(2) {
                    let difference: f64 = to_f64(&(self._observed[crate::numeric::checked_scratch_index(high)])) - to_f64(&(self._observed[crate::numeric::checked_scratch_index(low)]));
                    if difference > inversion_bound {
                        allowed = allowed & (!barry_core__code39_inversion_mask((9_i64 * high) + low));
                    } else if (-difference) > inversion_bound {
                        allowed = allowed & (!barry_core__code39_inversion_mask((9_i64 * low) + high));
                    }
                }
            }
        }
        return allowed;
    }

    /// Fit the word at the given run index, using the initial/reference state to constrain scale and ink.
    /// Reject excessive residuals or an insufficient winner/runner margin; publish match scratch only on success.
    pub fn _match(&mut self, runs: &[f64], start: i64, initial: bool, reference_bias: f64, reference_ratio: f64, quiet: f64) -> bool {
        let mut scale: f64 = 0.0_f64;
        let mut i: i64 = 0_i64;
        for i in 0_i64..9_i64 {
            let value: f64 = to_f64(&(runs[crate::numeric::checked_scratch_index(start + i)]));
            if value > scale {
                scale = value;
            }
        }
        i = 0_i64;
        for i in 0_i64..9_i64 {
            { let __barry_value = (to_f64(&(runs[crate::numeric::checked_scratch_index(start + i)])) as f64) / (scale as f64); let __barry_index = crate::numeric::checked_scratch_index(i); self._observed[__barry_index] = __barry_value; };
        }
        let e0: f64 = to_f64(&(self._observed[crate::numeric::checked_scratch_index(0_i64)]));
        let e1: f64 = e0 + to_f64(&(self._observed[crate::numeric::checked_scratch_index(1_i64)]));
        let e2: f64 = e1 + to_f64(&(self._observed[crate::numeric::checked_scratch_index(2_i64)]));
        let e3: f64 = e2 + to_f64(&(self._observed[crate::numeric::checked_scratch_index(3_i64)]));
        let e4: f64 = e3 + to_f64(&(self._observed[crate::numeric::checked_scratch_index(4_i64)]));
        let e5: f64 = e4 + to_f64(&(self._observed[crate::numeric::checked_scratch_index(5_i64)]));
        let e6: f64 = e5 + to_f64(&(self._observed[crate::numeric::checked_scratch_index(6_i64)]));
        let e7: f64 = e6 + to_f64(&(self._observed[crate::numeric::checked_scratch_index(7_i64)]));
        let e8: f64 = e7 + to_f64(&(self._observed[crate::numeric::checked_scratch_index(8_i64)]));
        let edge_total: f64 = (((((((e0 + e1) + e2) + e3) + e4) + e5) + e6) + e7) + e8;
        let edge_indexed: f64 = (((((((e0 + (2.0_f64 * e1)) + (3.0_f64 * e2)) + (4.0_f64 * e3)) + (5.0_f64 * e4)) + (6.0_f64 * e5)) + (7.0_f64 * e6)) + (8.0_f64 * e7)) + (9.0_f64 * e8);
        let edge_black: f64 = (((e0 + e2) + e4) + e6) + e8;
        let suffix0: f64 = edge_total;
        let suffix1: f64 = suffix0 - e0;
        let suffix2: f64 = suffix1 - e1;
        let suffix3: f64 = suffix2 - e2;
        let suffix4: f64 = suffix3 - e3;
        let suffix5: f64 = suffix4 - e4;
        let suffix6: f64 = suffix5 - e5;
        let suffix7: f64 = suffix6 - e6;
        let suffix8: f64 = e8;
        let centered_black_twice: f64 = (2.0_f64 * edge_black) - edge_total;
        let indexed_rhs: f64 = (edge_indexed - (4.0_f64 * edge_total)) - edge_black;
        let mut best: f64 = 1e+30_f64;
        let mut second: f64 = 1e+30_f64;
        let mut best_word: i64 = -1_i64;
        let mut best_narrow: f64 = 0.0_f64;
        let mut best_ratio: f64 = 0.0_f64;
        let mut best_bias: f64 = 0.0_f64;
        let mut word: i64 = 0_i64;
        if initial {
            word = 43_i64;
        }
        let mut allowed: i64 = 17592186044415_i64;
        if !initial {
            allowed = self._allowed_templates(e8);
        }
        while word < 44_i64 {
            if (allowed & (1_i64 << word)) == 0_i64 {
                if initial && (word == 43_i64) {
                    return false;
                }
                word += 1_i64;
                if initial && (word == 43_i64) {
                    word = 44_i64;
                }
                continue;
            }
            let pattern: i64 = code39_pattern(word);
            let mut edge_wide: f64 = 0.0_f64;
            let mut wide_total: f64 = 0.0_f64;
            let mut wide_indexed: f64 = 0.0_f64;
            let mut wide_black: f64 = 0.0_f64;
            let mut wide_square: f64 = 0.0_f64;
            let mut square_weight: f64 = 1.0_f64;
            if (pattern & 256_i64) != 0_i64 {
                edge_wide += suffix0;
                wide_total += 9.0_f64;
                wide_indexed += 45.0_f64;
                wide_black += 5.0_f64;
                wide_square += square_weight * 9.0_f64;
                square_weight += 2.0_f64;
            }
            if (pattern & 128_i64) != 0_i64 {
                edge_wide += suffix1;
                wide_total += 8.0_f64;
                wide_indexed += 44.0_f64;
                wide_black += 4.0_f64;
                wide_square += square_weight * 8.0_f64;
                square_weight += 2.0_f64;
            }
            if (pattern & 64_i64) != 0_i64 {
                edge_wide += suffix2;
                wide_total += 7.0_f64;
                wide_indexed += 42.0_f64;
                wide_black += 4.0_f64;
                wide_square += square_weight * 7.0_f64;
                square_weight += 2.0_f64;
            }
            if (pattern & 32_i64) != 0_i64 {
                edge_wide += suffix3;
                wide_total += 6.0_f64;
                wide_indexed += 39.0_f64;
                wide_black += 3.0_f64;
                wide_square += square_weight * 6.0_f64;
                square_weight += 2.0_f64;
            }
            if (pattern & 16_i64) != 0_i64 {
                edge_wide += suffix4;
                wide_total += 5.0_f64;
                wide_indexed += 35.0_f64;
                wide_black += 3.0_f64;
                wide_square += square_weight * 5.0_f64;
                square_weight += 2.0_f64;
            }
            if (pattern & 8_i64) != 0_i64 {
                edge_wide += suffix5;
                wide_total += 4.0_f64;
                wide_indexed += 30.0_f64;
                wide_black += 2.0_f64;
                wide_square += square_weight * 4.0_f64;
                square_weight += 2.0_f64;
            }
            if (pattern & 4_i64) != 0_i64 {
                edge_wide += suffix6;
                wide_total += 3.0_f64;
                wide_indexed += 24.0_f64;
                wide_black += 2.0_f64;
                wide_square += square_weight * 3.0_f64;
                square_weight += 2.0_f64;
            }
            if (pattern & 2_i64) != 0_i64 {
                edge_wide += suffix7;
                wide_total += 2.0_f64;
                wide_indexed += 17.0_f64;
                wide_black += 1.0_f64;
                wide_square += square_weight * 2.0_f64;
                square_weight += 2.0_f64;
            }
            if (pattern & 1_i64) != 0_i64 {
                edge_wide += suffix8;
                wide_total += 1.0_f64;
                wide_indexed += 9.0_f64;
                wide_black += 1.0_f64;
                wide_square += square_weight;
            }
            let wide_black_twice: f64 = (2.0_f64 * wide_black) - wide_total;
            let wide_variance_ten: f64 = ((10.0_f64 * wide_square) - (wide_total * wide_total)) - (wide_black_twice * wide_black_twice);
            let cross: f64 = (wide_indexed - (4.0_f64 * wide_total)) - wide_black;
            let wide_rhs_ten: f64 = ((10.0_f64 * edge_wide) - (wide_total * edge_total)) - (wide_black_twice * centered_black_twice);
            // Solve the cumulative-edge fit jointly for narrow width, wide excess,
            // and alternating ink. Fitting edges preserves within-word geometry;
            // the later residual gate still checks each individual element.
            let determinant: f64 = (80.0_f64 * wide_variance_ten) - ((10.0_f64 * cross) * cross);
            let narrow: f64 = (((indexed_rhs * wide_variance_ten) - (wide_rhs_ten * cross)) as f64) / (determinant as f64);
            let extra: f64 = (((80.0_f64 * wide_rhs_ten) - ((10.0_f64 * cross) * indexed_rhs)) as f64) / (determinant as f64);
            let bias: f64 = (((centered_black_twice - (wide_black_twice * extra)) as f64) / (5.0_f64 as f64)) - narrow;
            let wide: f64 = narrow + extra;
            if narrow > 0.0_f64 {
                let ratio: f64 = (wide as f64) / (narrow as f64);
                let ink: f64 = (bias as f64) / (narrow as f64);
                if (ratio >= 1.8_f64) && (ratio <= 3.2_f64) && ((ink).abs() <= 0.45_f64) && (initial || ((((ink - reference_bias)).abs() <= 0.2_f64) && (((ratio - reference_ratio)).abs() <= 0.6_f64))) {
                    let mut cost: f64 = (0.02_f64 * ink) * ink;
                    if !initial {
                        cost += (0.1_f64 * (ink - reference_bias)) * (ink - reference_bias);
                    }
                    let r0: f64 = (((to_f64(&(self._observed[crate::numeric::checked_scratch_index(0_i64)])) - (if (pattern & 256_i64) != 0_i64 { wide } else { narrow })) - (1.0_f64 * bias)) as f64) / (narrow as f64);
                    let r1: f64 = (((to_f64(&(self._observed[crate::numeric::checked_scratch_index(1_i64)])) - (if (pattern & 128_i64) != 0_i64 { wide } else { narrow })) - ((-1.0_f64) * bias)) as f64) / (narrow as f64);
                    let r2: f64 = (((to_f64(&(self._observed[crate::numeric::checked_scratch_index(2_i64)])) - (if (pattern & 64_i64) != 0_i64 { wide } else { narrow })) - (1.0_f64 * bias)) as f64) / (narrow as f64);
                    let r3: f64 = (((to_f64(&(self._observed[crate::numeric::checked_scratch_index(3_i64)])) - (if (pattern & 32_i64) != 0_i64 { wide } else { narrow })) - ((-1.0_f64) * bias)) as f64) / (narrow as f64);
                    let r4: f64 = (((to_f64(&(self._observed[crate::numeric::checked_scratch_index(4_i64)])) - (if (pattern & 16_i64) != 0_i64 { wide } else { narrow })) - (1.0_f64 * bias)) as f64) / (narrow as f64);
                    let r5: f64 = (((to_f64(&(self._observed[crate::numeric::checked_scratch_index(5_i64)])) - (if (pattern & 8_i64) != 0_i64 { wide } else { narrow })) - ((-1.0_f64) * bias)) as f64) / (narrow as f64);
                    let r6: f64 = (((to_f64(&(self._observed[crate::numeric::checked_scratch_index(6_i64)])) - (if (pattern & 4_i64) != 0_i64 { wide } else { narrow })) - (1.0_f64 * bias)) as f64) / (narrow as f64);
                    let r7: f64 = (((to_f64(&(self._observed[crate::numeric::checked_scratch_index(7_i64)])) - (if (pattern & 2_i64) != 0_i64 { wide } else { narrow })) - ((-1.0_f64) * bias)) as f64) / (narrow as f64);
                    let r8: f64 = (((to_f64(&(self._observed[crate::numeric::checked_scratch_index(8_i64)])) - (if (pattern & 1_i64) != 0_i64 { wide } else { narrow })) - (1.0_f64 * bias)) as f64) / (narrow as f64);
                    let valid: bool = !(((r0).abs() > 0.65_f64) || ((r1).abs() > 0.65_f64) || ((r2).abs() > 0.65_f64) || ((r3).abs() > 0.65_f64) || ((r4).abs() > 0.65_f64) || ((r5).abs() > 0.65_f64) || ((r6).abs() > 0.65_f64) || ((r7).abs() > 0.65_f64) || ((r8).abs() > 0.65_f64));
                    cost += ((r0 * r0) as f64) / (9.0_f64 as f64);
                    cost += ((r1 * r1) as f64) / (9.0_f64 as f64);
                    cost += ((r2 * r2) as f64) / (9.0_f64 as f64);
                    cost += ((r3 * r3) as f64) / (9.0_f64 as f64);
                    cost += ((r4 * r4) as f64) / (9.0_f64 as f64);
                    cost += ((r5 * r5) as f64) / (9.0_f64 as f64);
                    cost += ((r6 * r6) as f64) / (9.0_f64 as f64);
                    cost += ((r7 * r7) as f64) / (9.0_f64 as f64);
                    cost += ((r8 * r8) as f64) / (9.0_f64 as f64);
                    if valid {
                        if cost < best {
                            second = best;
                            best = cost;
                            best_word = word;
                            best_narrow = narrow;
                            best_ratio = ratio;
                            best_bias = ink;
                        } else if cost < second {
                            second = cost;
                        }
                    }
                }
            }
            if initial && (word == 43_i64) {
                if (best_word != 43_i64) || (best > 0.1_f64) {
                    return false;
                }
                let fitted_narrow: f64 = best_narrow * scale;
                if !((fitted_narrow > 0.0_f64) && (((quiet as f64) / (fitted_narrow as f64)) >= 2.5_f64)) {
                    return false;
                }
                allowed = self._allowed_templates(e8);
                word = 0_i64;
            } else {
                word += 1_i64;
                if initial && (word == 43_i64) {
                    word = 44_i64;
                }
            }
        }
        if (best_word < 0_i64) || (best > 0.1_f64) || ((second - best) < 0.04_f64) {
            return false;
        }
        { let __barry_value = best_word; self._word = __barry_value; };
        { let __barry_value = best; self._cost = __barry_value; };
        { let __barry_value = best_narrow * scale; self._narrow = __barry_value; };
        { let __barry_value = best_ratio; self._ratio = __barry_value; };
        { let __barry_value = best_bias; self._bias = __barry_value; };
        return self._narrow > 0.0_f64;
    }

    /// Test the framing pattern and preceding white quiet run; successful fits leave scale/bias scratch for the body walk.
    pub fn _try_start(&mut self, runs: &[f64], start: i64) -> bool {
        let first_bar: f64 = to_f64(&(runs[crate::numeric::checked_scratch_index(start)]));
        let quiet_ratio: f64 = (to_f64(&(runs[crate::numeric::checked_scratch_index(start - 1_i64)])) as f64) / (first_bar as f64);
        if (quiet_ratio < ((2.5_f64 as f64) / (3.65_f64 as f64))) || ((first_bar >= 1e-300_f64) && (quiet_ratio < ((2.5_f64 as f64) / (2.125_f64 as f64)))) {
            return false;
        }
        return ({ let __barry_arg_1 = start; let __barry_arg_2 = true; let __barry_arg_3 = 0.0_f64; let __barry_arg_4 = 0.0_f64; let __barry_arg_5 = to_f64(&(runs[crate::numeric::checked_scratch_index(start - 1_i64)])); self._match(&*runs, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5) } && (self._word == 43_i64));
    }

    /// Search black-run positions in steps of two; return the run index, or -1 when no complete start window remains.
    pub fn _next_start(&mut self, runs: &[f64], count: i64, mut start: i64) -> i64 {
        while (start + 29_i64) < count {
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
            let value: f64 = to_f64(&(runs[crate::numeric::checked_scratch_index(i)]));
            if !((value > 0.0_f64) && ((value - value) == 0.0_f64)) {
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
        { let __barry_value = "CODE_39".to_string(); self.symbology = __barry_value; };
        { let __barry_value = -1_i64; self.start_run = __barry_value; };
        { let __barry_value = -1_i64; self.end_run = __barry_value; };
        { let __barry_value = 1e+30_f64; self.error = __barry_value; };
        { let __barry_value = 0_i64; self.total_modules = __barry_value; };
        if (count < 31_i64) || (count > 801_i64) || (count > (runs.len() as i64)) {
            return false;
        }
        if !{ let __barry_arg_1 = count; self._valid_runs(&*runs, __barry_arg_1) } {
            return false;
        }
        let mut start: i64 = 1_i64;
        if first_black {
            start = 2_i64;
        }
        while (start + 29_i64) < count {
            start = { let __barry_arg_1 = count; let __barry_arg_2 = start; self._next_start(&*runs, __barry_arg_1, __barry_arg_2) };
            if start < 0_i64 {
                break;
            }
            let start_narrow: f64 = self._narrow;
            let mut previous_narrow: f64 = start_narrow;
            let mut previous_bias: f64 = self._bias;
            let reference_bias: f64 = self._bias;
            let reference_ratio: f64 = self._ratio;
            let mut cost: f64 = self._cost;
            let mut valid: bool = true;
            let mut position: i64 = start + 10_i64;
            let mut length: i64 = 0_i64;
            let mut stopped: bool = false;
            let mut stop_end: i64 = -1_i64;
            while valid && ((position + 9_i64) < count) {
                let gap: f64 = to_f64(&(runs[crate::numeric::checked_scratch_index(position - 1_i64)]));
                if !{ let __barry_arg_1 = position; let __barry_arg_2 = false; let __barry_arg_3 = reference_bias; let __barry_arg_4 = reference_ratio; let __barry_arg_5 = 0.0_f64; self._match(&*runs, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5) } {
                    valid = false;
                } else {
                    let relative: f64 = (self._narrow as f64) / (start_narrow as f64);
                    let step: f64 = (self._narrow as f64) / (previous_narrow as f64);
                    let local_gap: f64 = (((((gap as f64) / (previous_narrow as f64)) + previous_bias) + ((gap as f64) / (self._narrow as f64))) + self._bias) * 0.5_f64;
                    if (relative < 0.5_f64) || (relative > 2.0_f64) || (step < 0.65_f64) || (step > 1.55_f64) || (local_gap < 0.45_f64) || (local_gap > 1.8_f64) {
                        valid = false;
                    } else {
                        cost += self._cost + ((((local_gap - 1.0_f64) * (local_gap - 1.0_f64)) as f64) / (10.0_f64 as f64));
                        previous_narrow = self._narrow;
                        previous_bias = self._bias;
                        if self._word == 43_i64 {
                            if (length >= 1_i64) && (((to_f64(&(runs[crate::numeric::checked_scratch_index(position + 9_i64)])) as f64) / (self._narrow as f64)) >= 2.5_f64) {
                                stopped = true;
                                stop_end = position + 8_i64;
                            }
                            valid = false;
                        } else if length >= 64_i64 {
                            valid = false;
                        } else {
                            { let __barry_value = self._word; let __barry_index = crate::numeric::checked_scratch_index(length); self._codes[__barry_index] = __barry_value; };
                            length += 1_i64;
                            position += 10_i64;
                        }
                    }
                }
            }
            if stopped {
                let average: f64 = (cost as f64) / (to_f64(&((length + 2_i64))) as f64);
                if average < self.error {
                    let mut text: String = "".to_string();
                    let mut i = 0_i64;
                    while i < length {
                        text.push_str(code39_character(to_i64(&(self._codes[crate::numeric::checked_scratch_index(i)]))));
                        i += 1_i64;
                    }
                    { let __barry_value = text; self.text = __barry_value; };
                    { let __barry_value = start; self.start_run = __barry_value; };
                    { let __barry_value = stop_end; self.end_run = __barry_value; };
                    { let __barry_value = average; self.error = __barry_value; };
                    { let __barry_value = (16_i64 * (length + 2_i64)) - 1_i64; self.total_modules = __barry_value; };
                }
            }
            start += 2_i64;
        }
        return self.start_run >= 0_i64;
    }
}
