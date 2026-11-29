// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
// Test-only transport: appended to a fresh barry-wasm source snapshot, never shipped.
use wasm_bindgen::prelude::*;

/// Execute a shared fixture section and return independent observation bytes to JS.
///
/// Section 0 consumes framed kernel inputs; the state and graph sections construct
/// their own deterministic inputs. These bytes are observations for an independent
/// comparator, not expectations. wasm-bindgen borrows input for this synchronous
/// call and transfers the returned vector through its generated glue; no borrowed
/// arena survives the call. Invalid sections/inputs retain fixture failure behavior.
/// Clock/pool initialization belongs to the worker before entering this bridge.
#[wasm_bindgen(js_name = runNumericalProof)]
pub fn run_numerical_proof(section: u32, input: &[u8]) -> Vec<u8> {
    barry::rust_wasm_numerical_fixture::run_section(section, input)
}
