// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Copyable immutable grayscale byte-span transport for recognition.
//! The borrow never owns pixels or extends their lifetime. Width, height and byte
//! stride travel separately; callers validate accessible final-row bytes before
//! creating execution jobs. Reading a byte promotes unsigned intensity to i64.

//! Immutable borrowed pixels; no address representation enters shared policy.

/// Immutable borrowed grayscale byte transport; copying this handle does not copy pixels.
#[derive(Clone, Copy)]
pub(crate) struct BarryGray<'a> {
    data: &'a [u8],
}

impl<'a> BarryGray<'a> {
    /// Borrow the supplied byte span without copying or inferring dimensions/stride.
    /// The caller retains ownership and must keep data alive for this handle's lifetime.
    pub(crate) fn new(data: &'a [u8]) -> Self {
        Self { data }
    }

    /// Return the original immutable byte borrow with its original lifetime; no copy is made.
    pub(crate) fn as_slice(self) -> &'a [u8] {
        self.data
    }

    /// Return the number of accessible grayscale bytes, including any supplied row padding.
    pub(crate) fn len(self) -> usize {
        self.data.len()
    }

    /// Read one unsigned grayscale byte as i64; panic for negative or out-of-bounds byte indices.
    pub(crate) fn get(self, index: i64) -> i64 {
        let index = usize::try_from(index).expect("negative image index");
        i64::from(self.data[index])
    }
}

