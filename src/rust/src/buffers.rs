// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Retained numerical storage shared by native and Wasm execution.
//! Lengths are element counts, not byte counts. Constructors allocate vectors;
//! recognition workspaces retain and reuse these banks rather than borrowing results.

//! Retained numerical storage shared by native and Wasm execution.

/// Contiguous binary32 element storage retained by recognition workspaces.
pub(crate) type F32Buffer = Vec<f32>;
/// Contiguous binary64 element storage retained by recognition workspaces.
pub(crate) type F64Buffer = Vec<f64>;
/// Contiguous signed 64-bit element storage retained by recognition workspaces.
pub(crate) type I64Buffer = Vec<i64>;

/// Allocate an f32 buffer with len elements initialized to value; len is not bytes.
#[inline]
pub(crate) fn filled_f32(value: f32, len: usize) -> F32Buffer {
    vec![value; len]
}
/// Allocate an f64 buffer with len elements initialized to value; len is not bytes.
#[inline]
pub(crate) fn filled_f64(value: f64, len: usize) -> F64Buffer {
    vec![value; len]
}
/// Allocate an i64 buffer with len elements initialized to value; len is not bytes.
#[inline]
pub(crate) fn filled_i64(value: i64, len: usize) -> I64Buffer {
    vec![value; len]
}
/// Create an empty f32 buffer without allocating element storage.
#[inline]
pub(crate) fn empty_f32() -> F32Buffer {
    Vec::new()
}
/// Create an empty f64 buffer without allocating element storage.
#[inline]
pub(crate) fn empty_f64() -> F64Buffer {
    Vec::new()
}
/// Create an empty i64 buffer without allocating element storage.
#[inline]
pub(crate) fn empty_i64() -> I64Buffer {
    Vec::new()
}
