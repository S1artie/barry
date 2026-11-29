// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Explicit scalar numerical operations used by the recognition kernels.
//! Binary32 helpers retain a rounding boundary at each operation: multiplication
//! and addition are deliberately separate, not a fused multiply-add. Strict min/max
//! comparisons select the right operand on ties or unordered NaN comparisons.
//! Rust casts define truncation/saturation; floor and ceil remain separate operations.

/// Keep the signed/range guard without constructing a panic string on valid
/// JVM accesses. `Result::expect(&str)` otherwise materializes a UTF8 view in
/// every tight-loop access on the pinned backend.
/// Convert a signed element index to the target usize without wrapping.
/// Negative or target-width-overflowing values panic before buffer access.
#[inline]
pub(crate) fn checked_scratch_index(value: i64) -> usize {
    match usize::try_from(value) {
        Ok(index) => index,
        Err(_) => invalid_scratch_index(),
    }
}

/// Cold panic path kept out of valid tight-loop scratch accesses.
#[cold]
#[inline(never)]
fn invalid_scratch_index() -> ! {
    panic!("negative scratch index")
}

/// Round a binary64 value to binary32 using Rust cast semantics.
pub fn f32(value: f64) -> f32 { value as f32 }

/// Add two binary32 operands with a binary32 result rounding boundary.
pub fn f32_add(a: f32, b: f32) -> f32 { a + b }

/// Subtract two binary32 operands with a binary32 result rounding boundary.
pub fn f32_sub(a: f32, b: f32) -> f32 { a - b }

/// Multiply two binary32 operands separately from any subsequent addition.
pub fn f32_mul(a: f32, b: f32) -> f32 { a * b }

/// Divide two binary32 operands using IEEE floating-point exceptional values.
pub fn f32_div(a: f32, b: f32) -> f32 { a / b }

/// Return the binary32 exponential of x.
pub fn f32_exp(x: f32) -> f32 { x.exp() }

/// Return the binary32 natural logarithm; nonpositive values follow floating-point semantics.
pub fn f32_log(x: f32) -> f32 { x.ln() }

/// Return the binary32 square root; negative inputs produce NaN.
pub fn f32_sqrt(x: f32) -> f32 { x.sqrt() }

/// Interpret a u32-range signed integer as binary32 bits; panic outside that range.
pub fn f32_from_bits(bits: i64) -> f32 { f32::from_bits(u32::try_from(bits).expect("invalid binary32 bits")) }

/// Return the quadrant-aware angle in radians for Cartesian (x,y).
pub fn f64_atan2(y: f64, x: f64) -> f64 { y.atan2(x) }

/// Return the binary64 Euclidean magnitude of the two components.
pub fn f64_hypot(x: f64, y: f64) -> f64 { x.hypot(y) }

/// Return false for either infinity or NaN.
pub fn f64_isfinite(x: f64) -> bool { x.is_finite() }

/// Scalar conversion to i64; float implementations use Rust truncating/saturating casts.
pub trait NumericToI64 {
    /// Convert to signed 64-bit storage; floating implementations truncate and saturate.
    fn numeric_to_i64(&self) -> i64;
}
/// Scalar conversion to binary64; boolean values map to zero or one.
pub trait NumericToF64 {
    /// Convert to binary64; large integer values may lose low-order precision.
    fn numeric_to_f64(&self) -> f64;
}
impl NumericToI64 for i64 {
    /// Convert this scalar to i64; floats truncate with Rust saturation and booleans map to 0/1.
    fn numeric_to_i64(&self) -> i64 {
        *self
    }
}
impl NumericToI64 for f64 {
    /// Convert this scalar to i64; floats truncate with Rust saturation and booleans map to 0/1.
    fn numeric_to_i64(&self) -> i64 {
        *self as i64
    }
}
impl NumericToI64 for f32 {
    /// Convert this scalar to i64; floats truncate with Rust saturation and booleans map to 0/1.
    fn numeric_to_i64(&self) -> i64 {
        *self as i64
    }
}
impl NumericToI64 for bool {
    /// Convert this scalar to i64; floats truncate with Rust saturation and booleans map to 0/1.
    fn numeric_to_i64(&self) -> i64 {
        if *self {
            1
        } else {
            0
        }
    }
}
impl NumericToF64 for f64 {
    /// Convert this scalar to binary64; integer precision may round and booleans map to 0/1.
    fn numeric_to_f64(&self) -> f64 {
        *self
    }
}
impl NumericToF64 for f32 {
    /// Convert this scalar to binary64; integer precision may round and booleans map to 0/1.
    fn numeric_to_f64(&self) -> f64 {
        *self as f64
    }
}
impl NumericToF64 for i64 {
    /// Convert this scalar to binary64; integer precision may round and booleans map to 0/1.
    fn numeric_to_f64(&self) -> f64 {
        *self as f64
    }
}
impl NumericToF64 for i32 {
    /// Convert this scalar to binary64; integer precision may round and booleans map to 0/1.
    fn numeric_to_f64(&self) -> f64 {
        *self as f64
    }
}
impl NumericToF64 for bool {
    /// Convert this scalar to binary64; integer precision may round and booleans map to 0/1.
    fn numeric_to_f64(&self) -> f64 {
        if *self {
            1.0
        } else {
            0.0
        }
    }
}
/// Convert through the supported scalar conversion trait; floating casts truncate and saturate.
pub fn to_i64<T: NumericToI64 + ?Sized>(v: &T) -> i64 { v.numeric_to_i64() }
/// Convert through the supported scalar conversion trait; large integers may round.
pub fn to_f64<T: NumericToF64 + ?Sized>(v: &T) -> f64 { v.numeric_to_f64() }
// Keep the qualified right-hand choice on ties and unordered comparisons.
/// Return a only when a < b; ties and unordered comparisons return b.
pub fn minimum<T: PartialOrd>(a: T, b: T) -> T {
    if a < b { a } else { b }
}

/// Return a only when a > b; ties and unordered comparisons return b.
pub fn maximum<T: PartialOrd>(a: T, b: T) -> T {
    if a > b { a } else { b }
}
/// Return the least integral floating value not smaller than v.
pub fn ceil(v: f64) -> f64 { v.ceil() }
/// Return the binary64 cosine of an angle in radians.
pub fn cos(v: f64) -> f64 { v.cos() }
/// Return the greatest integral floating value not greater than v.
pub fn floor(v: f64) -> f64 { v.floor() }
/// Return the binary64 natural logarithm using floating-point domain semantics.
pub fn log(v: f64) -> f64 { v.ln() }
/// Return the binary64 sine of an angle in radians.
pub fn sin(v: f64) -> f64 { v.sin() }
/// Return the binary64 square root using floating-point domain semantics.
pub fn sqrt(v: f64) -> f64 { v.sqrt() }
