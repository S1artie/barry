// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Browser transport for the Rust implementation. Pixel storage belongs to
//! each owner; JavaScript uploads once into that storage, never through a slice
//! binding that would allocate and copy a second frame.
#[cfg(target_arch = "wasm32")]
mod browser;
