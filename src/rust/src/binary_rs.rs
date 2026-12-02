// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Shortened binary-field Reed–Solomon codes with consecutive roots starting at α.

use crate::clock::perf_counter;
use crate::datamatrix::tables::{dm_gf_exp, dm_gf_log};

struct Tables<const N: usize> {
    exp: [u16; N],
    log: [u16; N],
}

const fn tables<const N: usize>(primitive: usize) -> Tables<N> {
    let mut out = Tables { exp: [0; N], log: [0; N] };
    let mut value = 1;
    let mut i = 0;
    while i < N - 1 {
        out.exp[i] = value as u16;
        out.log[value] = i as u16;
        value <<= 1;
        if value & N != 0 {
            value ^= primitive;
        }
        i += 1;
    }
    out
}

static GF4: Tables<16> = tables(0x13);
static GF6: Tables<64> = tables(0x43);
static GF10: Tables<1024> = tables(0x409);
static GF12: Tables<4096> = tables(0x1069);
// Han Xin payload blocks use a different primitive polynomial from ECC200:
// Zint https://github.com/zint/zint/blob/4896136bdbebb1a0908a5cc419513efa5bf4bf70/backend/hanxin.c#L1116-L1133
// (hx_add_ecc: 0x163 and first root α); BWIPP hanxin.rsparams and hanxin.gencoeffs.
static HAN_XIN_GF8: Tables<256> = tables(0x163);

#[derive(Clone, Copy)]
struct Field {
    period: usize,
    // ECC200 and Aztec's eight-bit words use the identical primitive element.
    tables: Option<(&'static [u16], &'static [u16])>,
}

impl Field {
    fn new(bits: usize) -> Self {
        let tables = match bits {
            4 => Some((&GF4.exp[..], &GF4.log[..])),
            6 => Some((&GF6.exp[..], &GF6.log[..])),
            8 => None,
            10 => Some((&GF10.exp[..], &GF10.log[..])),
            12 => Some((&GF12.exp[..], &GF12.log[..])),
            _ => unreachable!(),
        };
        Self { period: (1 << bits) - 1, tables }
    }

    #[inline]
    fn exp(self, index: usize) -> u16 {
        match self.tables {
            Some((exp, _)) => exp[index],
            None => dm_gf_exp(index as i64) as u16,
        }
    }

    #[inline]
    fn log(self, value: u16) -> usize {
        debug_assert_ne!(value, 0);
        match self.tables {
            Some((_, log)) => log[usize::from(value)] as usize,
            None => dm_gf_log(i64::from(value)) as usize,
        }
    }

    #[inline]
    fn mul(self, a: u16, b: u16) -> u16 {
        if a == 0 || b == 0 {
            return 0;
        }
        let sum = self.log(a) + self.log(b);
        self.exp(if sum >= self.period { sum - self.period } else { sum })
    }

    fn div(self, a: u16, b: u16) -> u16 {
        debug_assert_ne!(b, 0);
        if a == 0 {
            return 0;
        }
        let sum = self.log(a) + self.period - self.log(b);
        self.exp(if sum >= self.period { sum - self.period } else { sum })
    }

    fn eval(self, ascending: &[u16], x: u16) -> u16 {
        ascending.iter().rev().fold(0, |acc, &word| self.mul(acc, x) ^ word)
    }

    fn syndrome(self, words: &[u16], index: usize) -> u16 {
        let x = self.exp((index + 1) % self.period);
        words.iter().fold(0, |acc, &word| self.mul(acc, x) ^ word)
    }
}

/// Seven linear-size reused polynomial banks; no candidate-time allocation.
pub(crate) struct Scratch {
    banks: Box<[u16]>,
}

impl Scratch {
    pub(crate) fn new(capacity: usize) -> Self {
        Self { banks: vec![0; 7 * (capacity + 1)].into_boxed_slice() }
    }

    /// Mask entries mark erasures; the returned count includes only changed words.
    /// On failure the input is disposable. Check the recovered stream independently.
    pub(crate) fn correct(&mut self, words: &mut [u16], erased: &[bool], width: usize,
                          parity: usize, deadline: f64) -> Option<usize> {
        self.correct_in_field(words, erased, Field::new(width), parity, deadline)
    }

    pub(crate) fn correct_han_xin(&mut self, words: &mut [u16], erased: &[bool],
                                 parity: usize, deadline: f64) -> Option<usize> {
        let field = Field { period: 255, tables: Some((&HAN_XIN_GF8.exp, &HAN_XIN_GF8.log)) };
        self.correct_in_field(words, erased, field, parity, deadline)
    }

    fn correct_in_field(&mut self, words: &mut [u16], erased: &[bool], field: Field,
                        parity: usize, deadline: f64) -> Option<usize> {
        let n = words.len();
        if n > field.period || n >= self.banks.len() / 7
            || erased.len() != n || parity == 0
            || parity >= n || words.iter().any(|&v| usize::from(v) > field.period)
            || perf_counter() >= deadline
        {
            return None;
        }
        let erasures = erased.iter().filter(|&&erased| erased).count();
        if erasures > parity {
            return None;
        }
        let width = self.banks.len() / 7;
        let mut chunks = self.banks.chunks_exact_mut(width);
        let [s, e, work, c, b, previous, locator] = std::array::from_fn(|_| chunks.next().unwrap());
        let s = &mut s[..parity];
        for (i, value) in s.iter_mut().enumerate() {
            if i % 32 == 0 && perf_counter() >= deadline {
                return None;
            }
            *value = field.syndrome(words, i);
        }
        if s.iter().all(|&v| v == 0) {
            return (perf_counter() < deadline).then_some(0);
        }

        // Multiplying S(z) by the erasure locator removes those terms from
        // coefficients at and above its degree. BM sees only unknown errors.
        let e = &mut e[..=erasures];
        e.fill(0);
        e[0] = 1;
        let mut included = 0;
        for (i, &missing) in erased.iter().enumerate() {
            if !missing {
                continue;
            }
            if i % 32 == 0 && perf_counter() >= deadline {
                return None;
            }
            let x = field.exp(n - 1 - i);
            included += 1;
            for j in (1..=included).rev() {
                e[j] ^= field.mul(e[j - 1], x);
            }
        }
        let modified = &mut work[..parity - erasures];
        for (i, m) in modified.iter_mut().enumerate() {
            if i % 32 == 0 && perf_counter() >= deadline {
                return None;
            }
            *m = e.iter().enumerate().fold(0, |acc, (j, &v)|
                acc ^ field.mul(v, s[i + erasures - j]));
        }
        let c = &mut c[..=modified.len()];
        let b = &mut b[..=modified.len()];
        c.fill(0);
        b.fill(0);
        c[0] = 1;
        b[0] = 1;
        let (mut order, mut b_degree, mut shift, mut last) = (0, 0, 1, 1);
        for (i, &value) in modified.iter().enumerate() {
            if i % 32 == 0 && perf_counter() >= deadline {
                return None;
            }
            let mut delta = value;
            for j in 1..=order {
                delta ^= field.mul(c[j], modified[i - j]);
            }
            if delta == 0 {
                shift += 1;
                continue;
            }
            let promotes = 2 * order <= i;
            if promotes {
                previous[..=order].copy_from_slice(&c[..=order]);
            }
            let scale = field.div(delta, last);
            for j in 0..=b_degree {
                c[j + shift] ^= field.mul(scale, b[j]);
            }
            if promotes {
                b[..=order].copy_from_slice(&previous[..=order]);
                b_degree = order;
                order = i + 1 - order;
                shift = 1;
                last = delta;
            } else {
                shift += 1;
            }
        }
        if 2 * order + erasures > parity || c[order] == 0 {
            return None;
        }
        let degree = order + erasures;
        let locator = &mut locator[..=degree];
        locator.fill(0);
        for (i, &x) in e.iter().enumerate() {
            if i % 32 == 0 && perf_counter() >= deadline {
                return None;
            }
            for (j, &y) in c[..=order].iter().enumerate() {
                locator[i + j] ^= field.mul(x, y);
            }
        }
        let omega = &mut work[..degree];
        for (i, coefficient) in omega.iter_mut().enumerate() {
            if i % 32 == 0 && perf_counter() >= deadline {
                return None;
            }
            *coefficient = (0..=i).fold(0, |v, j| v ^ field.mul(locator[j], s[i - j]));
        }
        // Search only distinct legal positions in this shortened symbol.
        let (mut roots, mut errors, mut changed) = (0, 0, 0);
        for (i, word) in words.iter_mut().enumerate() {
            if i % 32 == 0 && perf_counter() >= deadline {
                return None;
            }
            let inverse_x = field.exp((field.period - (n - 1 - i)) % field.period);
            if field.eval(locator, inverse_x) != 0 {
                continue;
            }
            roots += 1;
            errors += usize::from(!erased[i]);
            let square = field.mul(inverse_x, inverse_x);
            let derivative = locator[1..].iter().step_by(2).rev().fold(0,
                |acc, &coefficient| field.mul(acc, square) ^ coefficient);
            if derivative == 0 {
                return None;
            }
            // With first root α, no additional X factor enters the magnitude.
            let magnitude = field.div(field.eval(omega, inverse_x), derivative);
            if magnitude != 0 {
                changed += 1;
                *word ^= magnitude;
            } else if !erased[i] {
                return None;
            }
        }
        if roots != degree || errors != order || 2 * errors + erasures > parity {
            return None;
        }
        for i in 0..parity {
            if (i % 32 == 0 && perf_counter() >= deadline) || field.syndrome(words, i) != 0 {
                return None;
            }
        }
        (perf_counter() < deadline).then_some(changed)
    }
}
