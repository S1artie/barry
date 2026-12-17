// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Frame actor contract and deployment CPU observation.
//! Actors borrow a validated frame only while run is active. Priority separates
//! ready work from source exploration; admission is bounded by the execution owner
//! and does not transfer pixel ownership to queued actor handles.

//! Self-contained family work, distinct from synchronous borrowed numerical descriptors.
//!
//! An actor owns its record pool and numerical scratch. The scheduler transfers
//! only an exclusive actor lease and an immutable frame image; no owner IDs or
//! RefCell references are published. Implementations must retire every frame task
//! before the borrowed image root exits, including unwind and cancellation.
use super::MatrixImage;
use crate::SymbologySet;
use std::sync::{Arc, Mutex};

/// Exclusive Send actor that owns its record/scratch state but only borrows the frame during run.
pub(crate) trait FrameTask: Send {
    /// Execute the actor/job exclusively for this invocation; the supplied frame borrow must not be retained.
    fn run(&mut self, image: MatrixImage<'_>, deadline: f64, requested: SymbologySet);
}

/// Reference-counted actor handle; the mutex serializes execution and contains no pixel ownership.
pub(crate) type FrameTaskHandle = Arc<Mutex<dyn FrameTask>>;

/// Scheduling class for frame actors; ready decode work is distinct from source exploration.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum FramePriority {
    /// Work whose decoding dependencies are already ready.
    ReadyDecode,
    /// Source fitting that interprets encoded fields, on the owner only.
    OwnerSource,
    /// Image measurements and geometry, eligible for helper execution.
    Source,
}

// Hardware observation is distinct from the backend's initialized capacity.
// Capture this at owner/pool construction, never inside a processing clock.
#[cfg(target_arch = "wasm32")]
#[wasm_bindgen::prelude::wasm_bindgen(inline_js = "
export function barry_observed_hardware_cpus() {
    const value = globalThis.navigator?.hardwareConcurrency;
    return Number.isSafeInteger(value) && value > 0 && value <= 0xffffffff ? value : 0;
}
")]
extern "C" {
    /// Read a positive bounded navigator hardwareConcurrency value, or zero when unavailable.
    fn barry_observed_hardware_cpus() -> usize;
}

/// Return the hardware concurrency observation, or None if the host cannot report a valid value.
#[cfg(any(test, target_arch = "wasm32"))]
pub(super) fn observed_available_cpus() -> Option<usize> {
    #[cfg(target_arch = "wasm32")]
    {
        let observed = barry_observed_hardware_cpus();
        (observed > 0).then_some(observed)
    }
    #[cfg(not(target_arch = "wasm32"))]
    {
        std::thread::available_parallelism().ok().map(std::num::NonZeroUsize::get)
    }
}
