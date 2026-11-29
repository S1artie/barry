// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Deadline clock domains for native calls and browser worker realms.
//! Native elapsed seconds share one process Instant. Browser epoch milliseconds are
//! translated into seconds from one immutable common origin, so helper admission
//! compares the original absolute deadline rather than restarting a timeout.

//! One clock domain for public transports, algorithm deadlines and participants.
//!
//! JNI correlates elapsed Java durations to the native Instant domain. Browser
//! initialization publishes the owning realm's `performance.timeOrigin` once,
//! before any owner/helper becomes ready. Every realm subtracts that same origin
//! from `performance.timeOrigin + performance.now()`; raw worker `now()` values
//! must never be compared.

#[cfg(not(target_arch = "wasm32"))]
mod platform {
    use std::sync::LazyLock;
    use std::time::Instant;

    static ORIGIN: LazyLock<Instant> = LazyLock::new(Instant::now);

    /// Return seconds in this runtime's shared deadline clock domain.
    /// The value is suitable for elapsed durations and absolute internal deadlines,
    /// not a wall-clock timestamp for external serialization.
    pub(super) fn perf_counter() -> f64 {
        ORIGIN.elapsed().as_secs_f64()
    }
}


/// Translate epoch milliseconds into seconds relative to the common worker origin.
#[cfg(any(target_arch = "wasm32", test))]
fn relative_seconds(epoch_ms: f64, common_origin_ms: f64) -> f64 {
    (epoch_ms - common_origin_ms) / 1000.0
}

/// Install a finite nonnegative millisecond origin exactly once.
/// Repeated bit-identical origins succeed; invalid or different origins return an error.
#[cfg(any(target_arch = "wasm32", test))]
fn initialize_origin(
    origin: &std::sync::OnceLock<f64>, common_origin_ms: f64,
) -> Result<(), &'static str> {
    if !common_origin_ms.is_finite() || common_origin_ms < 0.0 {
        return Err("invalid browser clock origin");
    }
    let initialized = origin.get_or_init(|| common_origin_ms);
    if initialized.to_bits() != common_origin_ms.to_bits() {
        return Err("browser clock origin already initialized");
    }
    Ok(())
}

#[cfg(target_arch = "wasm32")]
mod platform {
    use std::sync::OnceLock;
    use wasm_bindgen::prelude::wasm_bindgen;

    #[wasm_bindgen(inline_js = "
const barryPerformance = globalThis.performance;
const barryRealmOrigin = barryPerformance.timeOrigin;
const barryPerformanceNow = barryPerformance.now.bind(barryPerformance);

export function barryEpochMilliseconds() {
    // Read a fresh time at every checkpoint; keep epoch addition before Rust subtraction.
    return barryRealmOrigin + barryPerformanceNow();
}
")]
    extern "C" {
        /// Read the browser epoch-millisecond clock shared across worker time origins.
        #[wasm_bindgen(js_name = barryEpochMilliseconds)]
        fn epoch_milliseconds() -> f64;
    }

    static COMMON_ORIGIN_MS: OnceLock<f64> = OnceLock::new();

    /// Initialize the browser-wide millisecond clock origin; reject invalid or changed origins.
    pub(crate) fn initialize_browser_clock(common_origin_ms: f64) -> Result<(), &'static str> {
        super::initialize_origin(&COMMON_ORIGIN_MS, common_origin_ms)
    }

    /// Return the installed common epoch origin in milliseconds; panic before initialization.
    pub(crate) fn browser_clock_origin_ms() -> f64 {
        *COMMON_ORIGIN_MS.get().expect("browser clock is not initialized")
    }

    /// Return seconds in this runtime's shared deadline clock domain.
    /// The value is suitable for elapsed durations and absolute internal deadlines,
    /// not a wall-clock timestamp for external serialization.
    pub(super) fn perf_counter() -> f64 {
        super::relative_seconds(epoch_milliseconds(), browser_clock_origin_ms())
    }
}

#[cfg(target_arch = "wasm32")]
pub(crate) use platform::{browser_clock_origin_ms, initialize_browser_clock};

/// Return seconds in this runtime's shared deadline clock domain.
/// The value is suitable for elapsed durations and absolute internal deadlines,
/// not a wall-clock timestamp for external serialization.
pub(crate) fn perf_counter() -> f64 {
    platform::perf_counter()
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::OnceLock;

    /// Regression contract: offset realms share deadlines not raw worker now.
    #[test]
    fn offset_realms_share_deadlines_not_raw_worker_now() {
        let owner_origin_ms = 1_000_000.0;
        let helper_origin_ms = owner_origin_ms + 250.0;
        let entry = relative_seconds(owner_origin_ms + 300.0, owner_origin_ms);
        let deadline = crate::decoding_deadline(entry, 100);
        let helper_before = relative_seconds(helper_origin_ms + 146.0, owner_origin_ms);
        let helper_after = relative_seconds(helper_origin_ms + 148.0, owner_origin_ms);
        assert!(helper_before < deadline);
        assert!(helper_after >= deadline);
        // Comparing the helper's unadjusted now would incorrectly admit work.
        assert!(148.0 / 1000.0 < deadline);
        assert_eq!(helper_before, relative_seconds(owner_origin_ms + 396.0, owner_origin_ms));
    }

    /// Regression contract: common origin is immutable and repeated initialization is idempotent.
    #[test]
    fn common_origin_is_immutable_and_repeated_initialization_is_idempotent() {
        let origin = OnceLock::new();
        assert!(initialize_origin(&origin, f64::NAN).is_err());
        assert!(initialize_origin(&origin, f64::INFINITY).is_err());
        assert!(initialize_origin(&origin, -1.0).is_err());
        assert!(origin.get().is_none());
        assert_eq!(initialize_origin(&origin, 1234.0), Ok(()));
        assert_eq!(initialize_origin(&origin, 1234.0), Ok(()));
        assert_eq!(initialize_origin(&origin, 1235.0),
            Err("browser clock origin already initialized"));
        assert_eq!(*origin.get().unwrap(), 1234.0);
    }
}
