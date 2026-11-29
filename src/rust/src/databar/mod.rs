// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

//! DataBar run observations and checked primary decoders. Input profiles contain
//! only runs bracketed by observed edges, with dark as the first and last run.

mod association;
mod component;
mod composite_payload;
mod expanded;
mod fixed;
pub(crate) mod metadata;
mod payload;
mod rows;
pub(crate) mod source;

/// Quantize one character or guard against its known module count. Both local
/// ratio and fit are independent of a checksum; neither can propose repairs.
fn modules<const N: usize>(runs: &[f64], total: u8, reference: f64) -> Option<[u8; N]> {
    if runs.len() != N || !reference.is_finite() || reference <= 0.0 {
        return None;
    }
    let pitch = runs.iter().sum::<f64>() / f64::from(total);
    if !(0.72..=1.32).contains(&(pitch / reference)) {
        return None;
    }
    let inverse = 1.0 / pitch;
    let mut out = [0; N];
    let mut sum = 0u16;
    for (width, &run) in out.iter_mut().zip(runs) {
        let value = run * inverse;
        let nearest = value.round();
        if !(1.0..=9.0).contains(&nearest) || (value - nearest).abs() > 0.48 {
            return None;
        }
        *width = nearest as u8;
        sum += u16::from(*width);
    }
    (sum == u16::from(total)).then_some(out)
}

const fn pascal() -> [[u32; 7]; 27] {
    let mut out = [[0; 7]; 27];
    let mut n = 0;
    while n < out.len() {
        out[n][0] = 1;
        let mut k = 1;
        while k <= n && k < out[0].len() {
            out[n][k] = out[n - 1][k - 1] + out[n - 1][k];
            k += 1;
        }
        n += 1;
    }
    out
}

const BINOM: [[u32; 7]; 27] = pascal();

fn compositions(total: i32, slots: usize, low: i32, high: i32) -> u32 {
    if slots == 0 {
        return u32::from(total == 0);
    }
    if low > high || total < low * slots as i32 || total > high * slots as i32 {
        return 0;
    }
    // Shift the minimum to zero, then use inclusion/exclusion for entries
    // greater than the maximum. All totals here are at most 19 modules.
    let step = high - low + 1;
    let mut residual = total - low * slots as i32;
    let mut count = 0i32;
    for j in 0..=slots {
        if residual < 0 {
            break;
        }
        let term = (BINOM[slots][j] * BINOM[residual as usize + slots - 1][slots - 1]) as i32;
        if j & 1 == 0 {
            count += term;
        } else {
            count -= term;
        }
        residual -= step;
    }
    count as u32
}

/// Lexicographic rank among ordered widths with the same sum, upper bound,
/// and the specified narrow-element condition. Used on odd and even subsets.
fn rank(widths: &[u8], maximum: u8, requires_one: bool) -> Option<u32> {
    let mut total = widths.iter().map(|&w| i32::from(w)).sum::<i32>();
    if !(1..=7).contains(&widths.len()) || total > 19 || !(1..=8).contains(&maximum)
        || widths.iter().any(|&w| !(1..=maximum).contains(&w))
        || (requires_one && !widths.contains(&1))
    {
        return None;
    }
    let mut result = 0;
    let mut needs_one = requires_one;
    for (i, &width) in widths.iter().enumerate() {
        let tail = widths.len() - i - 1;
        for lesser in 1..width {
            let residual = total - i32::from(lesser);
            result += compositions(residual, tail, 1, i32::from(maximum));
            if needs_one && lesser > 1 {
                result -= compositions(residual, tail, 2, i32::from(maximum));
            }
        }
        total -= i32::from(width);
        needs_one &= width != 1;
    }
    Some(result)
}

fn gtin(mut digits: u64) -> Option<[u8; 16]> {
    if digits >= 10_000_000_000_000 {
        return None;
    }
    let mut out = *b"0100000000000000";
    let mut sum = 0;
    for (i, slot) in out[2..15].iter_mut().rev().enumerate() {
        let digit = (digits % 10) as u8;
        *slot += digit;
        digits /= 10;
        sum += digit * if i & 1 == 0 { 3 } else { 1 };
    }
    out[15] += (10 - sum % 10) % 10;
    Some(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn width_rank_matches_enumerated_legal_subsets() {
        for (size, maximum) in [(4, 8u8), (7, 5)] {
            for requires_one in [false, true] {
                let mut counts = [0; 20];
                for number in 0..u32::from(maximum).pow(size) {
                    let mut widths = [0; 7];
                    let widths = &mut widths[..size as usize];
                    let mut n = number;
                    for w in widths.iter_mut().rev() {
                        *w = 1 + (n % u32::from(maximum)) as u8;
                        n /= u32::from(maximum);
                    }
                    let sum = widths.iter().map(|&w| usize::from(w)).sum::<usize>();
                    if sum <= 19 && (!requires_one || widths.contains(&1)) {
                        assert_eq!(rank(widths, maximum, requires_one), Some(counts[sum]));
                        counts[sum] += 1;
                    }
                }
            }
        }
    }

    #[test]
    fn formats_the_gtin_without_losing_leading_zeroes() {
        assert_eq!(gtin(1311234567890), Some(*b"0113112345678906"));
        assert_eq!(gtin(131123456789), Some(*b"0101311234567894"));
        assert_eq!(gtin(10_000_000_000_000), None);
    }
}
