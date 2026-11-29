// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Explicit browser helper-pool execution for shared-memory Wasm.
//! Initialization requires the dedicated-worker/isolation surface and a common clock
//! origin. Scoped parallel jobs borrow disjoint output slices and join before return;
//! retained helper lanes avoid constructing numerical workspaces per tile.
//! Shutdown rejects live owners; panic cleanup drains and poisons owner state.

//! Explicit browser threading with a caller-inclusive configured capacity.
//!
//! The dedicated owner computes in place while persistent Rayon helpers execute
//! disjoint borrowed spans. Every scope joins before its readers are released.
//! Only primitive descriptors survive begin/await; no native publication is used.
use super::MatrixImage;
use crate::algorithm::{self, BarryGray, CNNRegion, DataMatrixFrontend,
    DecodeEvidencePreparation, DecodeNumericalLane, DecodeNumerics, DecodePatternLane,
    DecodeRunInput, DecodeRunResult, DecodeRunWave, MatrixJobResult, MatrixJobWave,
    PortableWorkspace, QRFrontend, RecordPool, RegionDecoderKernel, RunInputSlots};
use crate::clock::{browser_clock_origin_ms, initialize_browser_clock, perf_counter};
use crate::options::{EanUpcSubtypeSet, ExecutionInfo, FrameMode, ItfOptions, QrSubtypeSet, SymbologySet};
use crate::pipeline::records::QrSourceIdentity;
use std::cell::{Cell, RefCell};
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::rc::Rc;
use std::sync::atomic::{AtomicU8, AtomicUsize, Ordering};
use wasm_bindgen::JsValue;
use std::sync::{Arc, Mutex};
#[path = "portable_frame.rs"]
mod portable_frame;
pub use portable_frame::{FrameClient, LocalizationScope};
use portable_frame::CallMetrics;

#[wasm_bindgen::prelude::wasm_bindgen(inline_js = "
export function barry_thread_isolation() {
    return globalThis.crossOriginIsolated === true &&
        typeof SharedArrayBuffer === 'function';
}
export function barry_dedicated_worker() {
    return typeof DedicatedWorkerGlobalScope !== 'undefined' &&
        globalThis instanceof DedicatedWorkerGlobalScope;
}
")]
extern "C" {
    /// Query the JavaScript isolation prerequisite for shared-memory helper startup.
    fn barry_thread_isolation() -> bool;
    /// Query whether initialization runs in the required dedicated worker realm.
    fn barry_dedicated_worker() -> bool;
}

#[cfg(not(target_feature = "atomics"))]
compile_error!("wasm-threads requires atomics, bulk-memory and rebuilt std");

const CAPACITY: usize = 2048;
const QUEUED: u8 = 0;
const RUNNING: u8 = 1;
const COMPLETE: u8 = 2;
const CANCELLED: u8 = 3;
const DEADLINE: u8 = 4;
const POOL_EMPTY: u8 = 0;
const POOL_STARTING: u8 = 1;
const POOL_READY: u8 = 2;
const POOL_CLOSED: u8 = 3;
static POOL: AtomicU8 = AtomicU8::new(POOL_EMPTY);
static OWNERS: AtomicUsize = AtomicUsize::new(0);
static PARTICIPANTS: AtomicUsize = AtomicUsize::new(0);
static OBSERVED_CPUS: AtomicUsize = AtomicUsize::new(0);

/// Call once in the dedicated owning Worker, after Wasm module initialization.
/// The argument is that Worker's immutable performance.timeOrigin, in ms.
/// Readiness includes an actual helper-side clock handshake, not just JS loading.
/// A failed initialization is terminal for this module/memory; never downgrade.
/// Initialize the explicit isolated dedicated-worker pool with a common clock origin.
/// Participants includes the owner. Returns a JS error for invalid setup or an
/// incompatible/live pool state; helper startup completes before successful return.
pub async fn initialize_thread_pool(common_origin_ms: f64, participants: usize) -> Result<(), JsValue> {
    if participants == 0 {
        return Err(JsValue::from_str("threaded execution requires a positive participant capacity"));
    }
    if !barry_thread_isolation() {
        return Err(JsValue::from_str("threaded execution requires cross-origin isolation"));
    }
    if !barry_dedicated_worker() {
        return Err(JsValue::from_str("threaded execution requires a dedicated worker"));
    }
    let available = super::source::observed_available_cpus()
        .ok_or_else(|| JsValue::from_str("observed browser CPU availability is unavailable"))?;
    if participants > available {
        return Err(JsValue::from_str("threaded participant capacity exceeds available browser CPUs"));
    }
    initialize_browser_clock(common_origin_ms).map_err(JsValue::from_str)?;
    match POOL.compare_exchange(POOL_EMPTY, POOL_STARTING, Ordering::AcqRel, Ordering::Acquire) {
        Ok(_) => (),
        Err(POOL_READY) if PARTICIPANTS.load(Ordering::Acquire) == participants => return Ok(()),
        Err(POOL_READY) => return Err(JsValue::from_str("threaded execution capacity is already initialized")),
        Err(POOL_STARTING) => return Err(JsValue::from_str("threaded execution initialization is in progress")),
        Err(_) => return Err(JsValue::from_str("threaded execution is closed")),
    }
    struct Startup;
    impl Drop for Startup {
        /// Retire the scope/resource on every exit, including unwind, before borrowed state can escape.
        fn drop(&mut self) {
            if POOL.load(Ordering::Acquire) == POOL_STARTING {
                POOL.store(POOL_CLOSED, Ordering::Release);
            }
        }
    }
    let _startup = Startup;
    let helpers = participants - 1;
    if helpers > 0 {
        wasm_bindgen_futures::JsFuture::from(wasm_bindgen_rayon::init_thread_pool(helpers)).await?;
        let ready = catch_unwind(AssertUnwindSafe(|| {
            assert!(rayon::current_thread_index().is_none(), "threaded owner must not be a pool helper");
            rayon::broadcast(|_| {
                assert_eq!(rayon::current_num_threads(), helpers, "unexpected helper capacity");
                initialize_browser_clock(common_origin_ms).expect("helper clock origin differs from owner");
                assert!(perf_counter().is_finite(), "invalid helper browser clock");
            });
        }));
        if ready.is_err() {
            return Err(JsValue::from_str("threaded helper readiness failed; close the complete worker subtree"));
        }
    }
    OBSERVED_CPUS.store(available, Ordering::Release);
    PARTICIPANTS.store(participants, Ordering::Release);
    POOL.store(POOL_READY, Ordering::Release);
    Ok(())
}

/// Close the module's dispatch gate after closing all owners. There is no Rayon
/// global-pool termination API: the JS transport must then terminate the owning
/// dedicated Worker and its helper, and must not reuse this module/memory.
/// Closing an individual Scanner does not close this reusable module-wide pool.
/// Close the browser helper pool only when no execution owners remain.
/// Returns a JS error instead of shutting down live borrowers.
pub fn close_thread_pool() -> Result<(), JsValue> {
    if OWNERS.load(Ordering::Acquire) != 0 {
        return Err(JsValue::from_str("threaded execution still has open owners"));
    }
    if POOL.load(Ordering::Acquire) == POOL_STARTING {
        return Err(JsValue::from_str("threaded execution initialization is in progress"));
    }
    POOL.store(POOL_CLOSED, Ordering::Release);
    Ok(())
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Phase { Idle, Numeric, Patterns, Matrix }
struct ExecutionState {
    shutdown: Cell<bool>, fatal: RefCell<Option<String>>, bound: Cell<bool>,
    in_call: Cell<bool>, phase: Cell<Phase>, jobs: Cell<usize>, states: [Cell<u8>; 128],
    participants: usize, metrics: Arc<CallMetrics>, frame: Cell<Option<FrameMode>>,
    sources: FrameClient,
}
impl ExecutionState {
    /// Panic after close (and, for execution state, after a fatal failure).
    fn require_open(&self) {
        assert!(!self.shutdown.get(), "decoding execution is closed");
        assert_eq!(POOL.load(Ordering::Acquire), POOL_READY, "threaded execution is not initialized");
        assert!(rayon::current_thread_index().is_none(), "decoding owner used on helper");
        self.require_healthy();
    }
    /// Panic if a prior fatal execution failure poisoned this state.
    fn require_healthy(&self) {
        if let Some(error) = self.fatal.borrow().as_ref() {
            panic!("fatal decoding worker error: {error}");
        }
    }
    /// Retain a fatal failure so future recognition cannot reuse potentially inconsistent scratch.
    fn poison(&self, message: String) {
        let mut fatal = self.fatal.borrow_mut();
        if fatal.is_none() { *fatal = Some(message); }
    }
    /// Cancel unclaimed work without treating ordinary cancellation as a fatal recognition error.
    fn cancel(&self) {
        for state in &self.states[..self.jobs.get()] {
            if matches!(state.get(), QUEUED | RUNNING) { state.set(CANCELLED); }
        }
    }
    /// Mark unfinished queued work as deadline-expired while retaining completed leaves.
    fn expire(&self) {
        for state in &self.states[..self.jobs.get()] {
            if state.get() == QUEUED { state.set(DEADLINE); }
        }
    }
    /// Retire outstanding claims before any borrowed input or output can be released.
    fn drain(&self) {
        // All actual computation has already joined its in-place scope. The
        // reusable state contains only pending descriptors, never live borrows.
        self.cancel();
        self.phase.set(Phase::Idle);
        self.jobs.set(0);
    }
    /// Record an unwind payload as a fatal execution failure and retire outstanding work.
    fn failure(&self, payload: &(dyn std::any::Any + Send)) {
        let message = if let Some(message) = payload.downcast_ref::<&str>() {
            (*message).to_owned()
        } else if let Some(message) = payload.downcast_ref::<String>() {
            message.clone()
        } else { "worker panic".to_owned() };
        self.poison(message);
        self.drain();
    }
}


/// Convert a nonnegative extent to target usize; panic instead of wrapping.
fn size(n: i64) -> usize { usize::try_from(n).expect("negative decoding extent") }
/// Compute a checked allocation/span extent; reject negative or overflowing dimensions.
fn product(a: i64, b: i64) -> usize {
    size(a.checked_mul(b).expect("decoding extent overflow"))
}
/// Validate positive pixel dimensions, byte stride and the accessible last-row span.
fn validate_image(pixels: BarryGray<'_>, width: i64, height: i64, stride: i64) {
    assert!(width > 0 && height > 0 && stride >= width, "invalid borrowed grayscale image");
    let needed = (height - 1).checked_mul(stride).and_then(|n| n.checked_add(width))
        .expect("image extent overflow");
    assert!(pixels.as_slice().len() >= size(needed), "short borrowed grayscale image");
}

// in_place_scope keeps the owner's non-Send state on its dedicated worker.
/// Run owner and helper branches within one joined scope so no borrowed task outlives the call.
fn pair<A, B: Send>(state: &ExecutionState, owner: impl FnOnce() -> A,
    helper: impl FnOnce() -> B + Send) -> (A, B) {
    let mut other = None;
    let state_metrics = Arc::clone(&state.metrics);
    let outcome = catch_unwind(AssertUnwindSafe(|| {
        let value = rayon::in_place_scope(|scope| {
            scope.spawn(|_| {
                let helper = Mutex::new(Some(helper));
                let result = Mutex::new(None);
                rayon::broadcast(|context| {
                    if context.index() == 0 {
                        let _active = state_metrics.enter();
                        *result.lock().unwrap() = Some(helper.lock().unwrap().take().unwrap()());
                    }
                });
                other = result.into_inner().unwrap();
            });
            let _active = state.metrics.enter();
            owner()
        });
        (value, other.expect("missing helper acknowledgment"))
    }));
    match outcome {
        Ok(result) => result,
        Err(failure) => {
            state.failure(&*failure);
            std::panic::resume_unwind(failure);
        }
    }
}

// These descriptors contain safe call-scoped slices, never address integers.
// split() is the sole authority for disjoint writes. Logical indices and tile
// boundaries remain native-identical, including the ordered moment reduction.
enum Numeric<'a> {
    Sample { pixels: BarryGray<'a>, width: i64, height: i64, stride: i64,
        origins: &'a [f64], deltas: &'a [f64], columns: i64,
        values: &'a mut [f64], valid: &'a mut [i64] },
    Moments { pixels: BarryGray<'a>, width: i64, height: i64, stride: i64,
        quad: &'a [f64], rows: i64, columns: i64, observed_only: bool,
        partials: &'a mut [[f64; 3]] },
    Guard { profile: &'a [f64], count: i64, kind: i64, positions: &'a [f64], widths: &'a [f64],
        minimum: f64, maximum: f64, errors: &'a mut [f64], amplitudes: &'a mut [f64] },
    Observations { profile: &'a [f64], count: i64, envelope: &'a [f64], offset: i64,
        side: i64, digits: i64, first_warp: i64, observed: &'a mut [f32], energies: &'a mut [f32] },
    Correlations { observed: &'a [f32], energies: &'a [f32], observations: i64,
        digits: i64, side: i64, screen: bool, first_warp: i64, minimum: f32, maximum: f32,
        scores: &'a mut [f32], output_base: usize },
    Seeds { pixels: BarryGray<'a>, width: i64, height: i64, stride: i64, forward: bool,
        first_cell: i64, cols: i64, rows: i64, nx: i64, ny: i64,
        features: &'a mut [f64], changes: &'a mut [i64] },
    Flanks { pixels: BarryGray<'a>, width: i64, height: i64, stride: i64,
        x: f64, y: f64, dx: f64, dy: f64, positions: &'a [i64],
        values: &'a mut [f64], valid: &'a mut [i64] },
    Runs { profile: &'a [f64], start: i64, count: i64, black: &'a [f64], white: &'a [f64],
        prefix: &'a [f64], low: f64, high: f64, window: i64, run_limit: i64,
        outputs: &'a mut [&'a mut DecodeRunInput], counts: &'a mut [i64], first_blacks: &'a mut [bool] },
}
impl<'a> Numeric<'a> {
    /// Split a job into disjoint output subspans while preserving global input coordinates.
    fn split(self, n: usize) -> (Self, Self) {
        match self {
            Self::Sample { pixels, width, height, stride, origins, deltas, columns, values, valid } => {
                let (a, b) = values.split_at_mut(n); let (c, d) = valid.split_at_mut(n);
                (Self::Sample { pixels, width, height, stride, origins, deltas, columns, values: a, valid: c },
                 Self::Sample { pixels, width, height, stride, origins, deltas, columns, values: b, valid: d })
            }
            Self::Moments { pixels, width, height, stride, quad, rows, columns, observed_only, partials } => {
                let (a, b) = partials.split_at_mut(n.div_ceil(256));
                (Self::Moments { pixels, width, height, stride, quad, rows, columns, observed_only, partials: a },
                 Self::Moments { pixels, width, height, stride, quad, rows, columns, observed_only, partials: b })
            }
            Self::Guard { profile, count, kind, positions, widths, minimum, maximum, errors, amplitudes } => {
                let (a, b) = errors.split_at_mut(n); let (c, d) = amplitudes.split_at_mut(n);
                (Self::Guard { profile, count, kind, positions, widths, minimum, maximum, errors: a, amplitudes: c },
                 Self::Guard { profile, count, kind, positions, widths, minimum, maximum, errors: b, amplitudes: d })
            }
            Self::Observations { profile, count, envelope, offset, side, digits, first_warp, observed, energies } => {
                let (a, b) = observed.split_at_mut(n * 28); let (c, d) = energies.split_at_mut(n);
                (Self::Observations { profile, count, envelope, offset, side, digits, first_warp, observed: a, energies: c },
                 Self::Observations { profile, count, envelope, offset, side, digits, first_warp, observed: b, energies: d })
            }
            Self::Correlations { observed, energies, observations, digits, side, screen, first_warp, minimum, maximum, scores, output_base } => {
                let (a, b) = scores.split_at_mut(n);
                (Self::Correlations { observed, energies, observations, digits, side, screen, first_warp, minimum, maximum, scores: a, output_base },
                 Self::Correlations { observed, energies, observations, digits, side, screen, first_warp, minimum, maximum, scores: b, output_base })
            }
            Self::Seeds { pixels, width, height, stride, forward, first_cell, cols, rows, nx, ny, features, changes } => {
                let (a, b) = features.split_at_mut(n * 3); let (c, d) = changes.split_at_mut(n * 2);
                (Self::Seeds { pixels, width, height, stride, forward, first_cell, cols, rows, nx, ny, features: a, changes: c },
                 Self::Seeds { pixels, width, height, stride, forward, first_cell, cols, rows, nx, ny, features: b, changes: d })
            }
            Self::Flanks { pixels, width, height, stride, x, y, dx, dy, positions, values, valid } => {
                let (a, b) = values.split_at_mut(n * 10); let (c, d) = valid.split_at_mut(n * 10);
                (Self::Flanks { pixels, width, height, stride, x, y, dx, dy, positions, values: a, valid: c },
                 Self::Flanks { pixels, width, height, stride, x, y, dx, dy, positions, values: b, valid: d })
            }
            Self::Runs { profile, start, count, black, white, prefix, low, high, window, run_limit, outputs, counts, first_blacks } => {
                let (a, b) = outputs.split_at_mut(n);
                let (c, d) = counts.split_at_mut(n); let (e, f) = first_blacks.split_at_mut(n);
                (Self::Runs { profile, start, count, black, white, prefix, low, high, window, run_limit, outputs: a, counts: c, first_blacks: e },
                 Self::Runs { profile, start, count, black, white, prefix, low, high, window, run_limit, outputs: b, counts: d, first_blacks: f })
            }
        }
    }
    /// Execute the actor/job exclusively for this invocation; the supplied frame borrow must not be retained.
    fn run(mut self, lane: &mut DecodeNumericalLane, base: usize, stop: usize,
        tile: usize, deadline: f64) -> bool {
        for first in (base..stop).step_by(tile) {
            if perf_counter() >= deadline { return false; }
            let end = (first + tile).min(stop);
            let a = first as i64; let b = end as i64;
            let lo = first - base; let hi = end - base;
            match &mut self {
                Self::Sample { pixels, width, height, stride, origins, deltas, columns, values, valid } => {
                    lane.sample_span(*pixels, *width, *height, *stride, origins, deltas, *columns,
                        a, b, a, &mut values[lo..hi], &mut valid[lo..hi]);
                }
                Self::Moments { pixels, width, height, stride, quad, rows, columns, observed_only, partials } => {
                    if !lane.moment_span(*pixels, *width, *height, *stride, quad, *rows, *columns,
                        *observed_only, a, b, &mut partials[lo / 256], deadline) { return false; }
                }
                Self::Guard { profile, count, kind, positions, widths, minimum, maximum, errors, amplitudes } => {
                    lane.guard_span(profile, *count, *kind, positions, widths, a, b, a, *minimum, *maximum,
                        &mut errors[lo..hi], &mut amplitudes[lo..hi]);
                }
                Self::Observations { profile, count, envelope, offset, side, digits, first_warp, observed, energies } => {
                    lane.observation_span(profile, *count, envelope, *offset, *side, *digits, *first_warp,
                        a, b, a, &mut observed[lo * 28..hi * 28], &mut energies[lo..hi]);
                }
                Self::Correlations { observed, energies, observations, digits, side, screen, first_warp, minimum, maximum, scores, output_base } => {
                    lane.correlation_span(observed, energies, *digits, *side, *screen, *first_warp,
                        *observations, a, b, (*output_base + first) as i64, *minimum, *maximum, &mut scores[lo..hi]);
                }
                Self::Seeds { pixels, width, height, stride, forward, first_cell, cols, rows, nx, ny, features, changes } => {
                    lane.seed_span(*pixels, *width, *height, *stride, *forward, *first_cell, *cols, *rows, *nx, *ny,
                        a, b, a, &mut features[lo * 3..hi * 3], &mut changes[lo * 2..hi * 2]);
                }
                Self::Flanks { pixels, width, height, stride, x, y, dx, dy, positions, values, valid } => {
                    lane.flank_span(*pixels, *width, *height, *stride, *x, *y, *dx, *dy, positions,
                        a, b, a, &mut values[lo * 10..hi * 10], &mut valid[lo * 10..hi * 10]);
                }
                Self::Runs { profile, start, count, black, white, prefix, low, high, window, run_limit, outputs, counts, first_blacks } => {
                    let row = &mut *outputs[lo];
                    if !lane.run_mode_span(profile, *start, *count, a, black, white, prefix,
                        *low, *high, *window, &mut row.threshold, &mut row.runs,
                        &mut row.reverse_runs, &mut row.edges, *run_limit, deadline) { return false; }
                    counts[lo] = lane.encoded_count;
                    first_blacks[lo] = lane.encoded_first_black;
                }
            }
        }
        true
    }
}

/// Execute a bounded numerical wave and drain every claimed tile before returning.
/// The original deadline limits new claims; completed tiles are not recomputed on expiry.
fn dispatch(state: &Rc<ExecutionState>, lane: &mut DecodeNumericalLane,
    helpers: &mut [Mutex<DecodeNumericalLane>], mut job: Numeric<'_>, total: usize,
    tile: usize, deadline: f64) -> bool {
    assert!(tile > 0);
    state.phase.set(Phase::Numeric);
    struct Drain(Rc<ExecutionState>);
    impl Drop for Drain {
        /// Retire the scope/resource on every exit, including unwind, before borrowed state can escape.
        fn drop(&mut self) {
            self.0.drain();
            if std::thread::panicking() { self.0.poison("owner decoding borrow scope unwound".into()); }
        }
    }
    let _drain = Drain(Rc::clone(state));
    let mut base = 0;
    while base < total {
        if perf_counter() >= deadline { return false; }
        let stop = total.min(base.saturating_add(CAPACITY * tile));
        let (wave, tail) = job.split(stop - base);
        job = tail;
        let jobs = (stop - base).div_ceil(tile);
        if jobs == 1 || helpers.is_empty() {
            let _active = state.metrics.enter();
            match catch_unwind(AssertUnwindSafe(|| wave.run(lane, base, stop, tile, deadline))) {
                Ok(true) => (), Ok(false) => return false,
                Err(failure) => { state.failure(&*failure); std::panic::resume_unwind(failure); }
            }
        } else {
            if !numeric_parallel(&state.metrics, lane, helpers, wave, base, stop, tile, deadline) {
                return false;
            }
        }
        base = stop;
    }
    perf_counter() < deadline
}

/// Partition independent output tiles across retained numerical lanes and join all borrowers.
fn numeric_parallel(metrics: &CallMetrics, lane: &mut DecodeNumericalLane,
    helpers: &[Mutex<DecodeNumericalLane>], job: Numeric<'_>, base: usize, stop: usize,
    tile: usize, deadline: f64) -> bool {
    let jobs = (stop - base).div_ceil(tile);
    let participants = (helpers.len() + 1).min(jobs);
    let owner_jobs = jobs.div_ceil(participants);
    let middle = base + owner_jobs * tile;
    let (owner_job, helper_job) = job.split(middle - base);
    let pending = Mutex::new((Some(helper_job), middle));
    let complete = AtomicU8::new(1);
    let value = rayon::in_place_scope(|scope| {
        scope.spawn(|_| {
            rayon::broadcast(|context| {
                if context.index() >= participants - 1 { return; }
                let (job, first, end) = {
                    let mut pending = pending.lock().unwrap();
                    let first = pending.1;
                    let end = stop.min(first + owner_jobs * tile);
                    if first == stop { return; }
                    let remaining = pending.0.take().expect("missing numerical descriptor");
                    let (job, rest) = remaining.split(end - first);
                    *pending = (Some(rest), end);
                    (job, first, end)
                };
                let _active = metrics.enter();
                let mut lane = helpers[context.index()].lock().unwrap();
                if !job.run(&mut lane, first, end, tile, deadline) {
                    complete.store(0, Ordering::Release);
                }
            });
        });
        let _active = metrics.enter();
        owner_job.run(lane, base, middle, tile, deadline)
    });
    value && complete.load(Ordering::Acquire) != 0
}

/// Scanner-scoped execution registration; callers must retire it before helper-pool shutdown.
pub struct ExecutionOwner { state: Rc<ExecutionState> }
impl ExecutionOwner {
    /// Register an execution owner with the requested participant count, including the caller.
    /// Invalid counts/backend capacity or failed helper setup are rejected before recognition.
    pub fn new(participants: usize) -> Self {
        assert!(participants > 0 && participants <= Self::available_participants(),
            "threaded participant limit exceeds initialized capacity");
        assert_eq!(POOL.load(Ordering::Acquire), POOL_READY, "threaded execution is not initialized");
        assert!(rayon::current_thread_index().is_none(), "decoding owner used on helper");
        let _ = browser_clock_origin_ms();
        let metrics = Arc::new(CallMetrics::new(Self::available_participants(),
            || rayon::current_thread_index().map_or(0, |index| index + 1)));
        let state = Rc::new(ExecutionState { shutdown: Cell::new(false), fatal: RefCell::new(None),
            bound: Cell::new(false), in_call: Cell::new(false), phase: Cell::new(Phase::Idle),
            jobs: Cell::new(0), states: std::array::from_fn(|_| Cell::new(CANCELLED)),
            participants, sources: FrameClient::new(Arc::clone(&metrics), participants - 1), metrics,
            frame: Cell::new(None) });
        OWNERS.fetch_add(1, Ordering::AcqRel);
        Self { state }
    }
    /// Return the participant capacity observed by this execution backend.
    pub fn available_participants() -> usize {
        if POOL.load(Ordering::Acquire) == POOL_READY { PARTICIPANTS.load(Ordering::Acquire) } else { 0 }
    }
    /// Clear per-call usage and localization metrics before the next call.
    pub fn reset_call_metrics(&self) {
        self.state.require_open();
        assert!(!self.state.in_call.get(), "reset during active decoding call");
        self.state.metrics.reset();
        self.state.sources.reset();
        self.state.frame.set(None);
    }
    /// Snapshot observed execution participation; this is usage metadata, not a speed claim.
    pub fn execution_info(&self) -> ExecutionInfo {
        ExecutionInfo { available_cpus: OBSERVED_CPUS.load(Ordering::Acquire),
            participant_limit: self.state.participants,
            pool_helpers: Self::available_participants().saturating_sub(1),
            participants_used: self.state.metrics.used.iter()
                .filter(|used| used.load(Ordering::Acquire) != 0).count(),
            peak_participants: self.state.metrics.peak.load(Ordering::Acquire) }
    }
    /// Return observed localization wall time in milliseconds when available.
    pub fn localization_ms(&self) -> Option<f64> {
        self.state.frame.get().map(|mode| if mode == FrameMode::DecodeRegions { 0. }
            else { self.state.sources.localization_ms() })
    }
    /// Borrow the image for the dynamic extent of body under the original deadline.
    /// The root guard cancels pending actors on unwind and drains readers before the
    /// image can leave scope. Queued handles never acquire ownership of the pixels.
    pub fn with_frame<R>(&self, image: MatrixImage<'_>, deadline: f64,
        requested: SymbologySet, mode: FrameMode, body: impl FnOnce() -> R) -> R {
        self.state.require_open();
        assert!(!self.state.in_call.get(), "reentrant decoding frame");
        validate_image(image.pixels, image.width, image.height, image.stride);
        assert!(!deadline.is_nan(), "NaN frame deadline");
        self.state.frame.set(Some(mode));
        if !requested.is_empty() && perf_counter() < deadline {
            self.state.metrics.used[0].store(1, Ordering::Release);
            self.state.metrics.peak.fetch_max(1, Ordering::AcqRel);
        }
        self.state.sources.begin(image, deadline, requested, mode);
        self.with_call(|| {
            let frame = self.frame_client();
            struct Root(FrameClient);
            impl Drop for Root {
                /// Retire the scope/resource on every exit, including unwind, before borrowed state can escape.
                fn drop(&mut self) { self.0.finish(std::thread::panicking()); }
            }
            let _root = Root(frame);
            body()
        })
    }
    /// Return a shared admission handle; it does not prolong any frame pixel borrow.
    pub fn frame_client(&self) -> FrameClient { self.state.sources.clone() }
    /// Attach frame sources and the workspace decoder to this owner; binding is exclusive.
    pub fn bind_workspace(&self, workspace: &mut PortableWorkspace) {
        workspace.attach_sources(self.frame_client());
        self.bind_decoder(&mut workspace.decoder);
    }
    /// Bind the decoder numerical backend to this owner, preserving its requested format set.
    pub fn bind_decoder(&self, decoder: &mut RegionDecoderKernel) { self.bind_numerics(&mut decoder.numerics); }
    /// Bind one unbound numerical backend; repeated binding or a closed owner panics.
    pub fn bind_numerics(&self, numerics: &mut DecodeNumerics) {
        self.state.require_open();
        assert!(numerics.__barry_execution.is_none(), "numerics already execution-bound");
        let mut client = self.client();
        client.set_symbologies(numerics.requested);
        numerics.__barry_execution = Some(client);
    }
    /// Create the exclusive bound client and its retained helper-lane state.
    fn client(&self) -> ExecutionClient {
        self.state.require_open();
        assert!(!self.state.bound.get(), "executor already bound");
        // Helper lanes are constructed once per owner, never per layer/job.
        let client = ExecutionClient { state: Rc::clone(&self.state),
            helper_numeric: (1..self.state.participants)
                .map(|_| Mutex::new(DecodeNumericalLane::new())).collect(),
            helper_patterns: (self.state.participants > 1).then(DecodePatternLane::new),
            helper_matrix: (self.state.participants > 1).then(MatrixLane::new),
            active: false, matrix_active: false, inputs: None, counts: [0; 50], first_blacks: [false; 50],
            deadline: f64::INFINITY, matrix_count: 0, dimensions: (0, 0, 0),
            matrix_inputs: vec![MatrixInput::EMPTY; 128].into_boxed_slice(), matrix_region: CNNRegion::new(),
            partials: [[0.; 3]; 128], closed: false,
            requested: SymbologySet::ALL, pattern_requested: SymbologySet::ALL,
            matrix_requested: SymbologySet::ALL, pattern_subtypes: EanUpcSubtypeSet::ALL,
            matrix_qr_subtypes: QrSubtypeSet::ALL,
            pattern_itf: ItfOptions::default(),
        };
        self.state.bound.set(true);
        client
    }
    /// Enter one nonreentrant recognition call and retire its work on every exit.
    /// An unwind drains borrowed jobs and permanently poisons the owner; ordinary
    /// deadline expiry is not poisoning.
    pub fn with_call<T>(&self, body: impl FnOnce() -> T) -> T {
        self.state.require_open();
        assert!(!self.state.in_call.replace(true), "reentrant decoding call");
        struct Scope<'a>(&'a ExecutionState);
        impl Drop for Scope<'_> {
            /// Retire the scope/resource on every exit, including unwind, before borrowed state can escape.
            fn drop(&mut self) {
                self.0.drain(); self.0.in_call.set(false);
                if std::thread::panicking() { self.0.poison("owner decoding call unwound".into()); }
            }
        }
        let scope = Scope(&self.state);
        let result = body(); drop(scope); self.state.require_healthy(); result
    }
    /// Retire pending execution and mark this object closed; subsequent recognition is invalid.
    /// Retained outputs are separate from borrowed input lifetimes.
    pub fn close(&mut self) {
        if !self.state.shutdown.replace(true) {
            self.state.drain();
            OWNERS.fetch_sub(1, Ordering::AcqRel);
        }
    }
}
impl Drop for ExecutionOwner { fn drop(&mut self) { self.close(); } }

#[derive(Clone, Copy)]
struct MatrixInput {
    corners: [f64; 8], family: i64, rows: i64, columns: i64, size: i64, origin: i64,
    qr_subtypes: QrSubtypeSet,
    polarity: i64, threshold: f64, contrast: f64, error: f64, admit_until: f64,
}
impl MatrixInput {
    const EMPTY: Self = Self { corners: [0.; 8], family: 0, rows: 0, columns: 0, size: 0,
        origin: 0, qr_subtypes: QrSubtypeSet::EMPTY, polarity: 0, threshold: 127.5, contrast: 255., error: 0.,
        admit_until: f64::INFINITY };
    /// Copy retained matrix input metadata into the lane-local region before frontend execution.
    fn region(self, region: &mut CNNRegion) {
        region.corners[..8].copy_from_slice(&self.corners);
        region.matrix_family = self.family; region.matrix_rows = self.rows; region.matrix_columns = self.columns;
        region.matrix_size = self.size; region.matrix_origin = self.origin; region.matrix_polarity = self.polarity;
        region.qr_subtypes = self.qr_subtypes;
        region.matrix_threshold = self.threshold; region.matrix_contrast = self.contrast; region.matrix_error = self.error;
    }
}
struct MatrixLane { records: RecordPool, qr: QRFrontend, dm: DataMatrixFrontend, region: CNNRegion }
impl MatrixLane {
    /// Construct a helper-local record pool and reusable QR/Data Matrix frontends.
    fn new() -> Self {
        let mut records = RecordPool::new();
        let qr = QRFrontend::new(&mut records);
        let dm = DataMatrixFrontend::new(&mut records);
        Self { records, qr, dm, region: CNNRegion::new() }
    }
    /// Run the selected admitted recognition operation into reusable result storage.
    /// Completion is independent of acceptance; disabled hypotheses do not become postfiltered results.
    fn execute(&mut self, input: MatrixInput, result: &mut MatrixJobResult,
        image: MatrixImage<'_>, corners: &[f64], identities: &[QrSourceIdentity], warps: &[f64],
        known_count: i64, deadline: f64, requested: SymbologySet, qr_subtypes: QrSubtypeSet) -> u8 {
        input.region(&mut self.region);
        execute_matrix(&self.records, &mut self.qr, &mut self.dm, &self.region,
            input, result, image, corners, identities, warps, known_count, deadline, requested, qr_subtypes)
    }
}
/// Run one admitted matrix-family frontend with known-source cleanup on every exit.
fn execute_matrix(records: &RecordPool, qr: &mut QRFrontend, dm: &mut DataMatrixFrontend,
    region: &CNNRegion, input: MatrixInput, result: &mut MatrixJobResult, image: MatrixImage<'_>,
    corners: &[f64], identities: &[QrSourceIdentity], warps: &[f64], known_count: i64, deadline: f64,
    requested: SymbologySet, qr_subtypes: QrSubtypeSet) -> u8 {
    if perf_counter() >= deadline { return DEADLINE; }
    let known = KnownSources(qr);
    known.0.set_subtypes(qr_subtypes);
    known.0.prepare_known_sources(records, corners, identities, warps, known_count);
    result.execute(records, &mut *known.0, dm, region, image.pixels, image.width, image.height,
        image.stride, input.family, deadline, input.admit_until, requested);
    validate_matrix(result);
    if result.complete && perf_counter() < deadline { COMPLETE }
    else { result.reset(); DEADLINE }
}

/// Exclusive bound numerical client with retained job metadata and helper lanes.
pub struct ExecutionClient {
    state: Rc<ExecutionState>, helper_numeric: Vec<Mutex<DecodeNumericalLane>>,
    helper_patterns: Option<DecodePatternLane>, helper_matrix: Option<MatrixLane>,
    active: bool, matrix_active: bool, inputs: Option<RunInputSlots>,
    counts: [i64; 50], first_blacks: [bool; 50], deadline: f64, matrix_count: usize,
    dimensions: (i64, i64, i64), matrix_inputs: Box<[MatrixInput]>, matrix_region: CNNRegion,
    partials: [[f64; 3]; 128], closed: bool,
    requested: SymbologySet, pattern_requested: SymbologySet, matrix_requested: SymbologySet,
    matrix_qr_subtypes: QrSubtypeSet,
    pattern_subtypes: EanUpcSubtypeSet,
    pattern_itf: ItfOptions,
}
impl std::fmt::Debug for ExecutionClient {
    /// Expose lifecycle metadata for debugging without copying numerical banks or borrowed pixels.
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("ExecutionClient").field("closed", &self.closed).finish()
    }
}
impl ExecutionClient {
    /// Replace admission formats while numerical mutation is allowed, before a wave begins.
    pub(crate) fn set_symbologies(&mut self, requested: SymbologySet) {
        self.numeric();
        self.requested = requested;
    }
    /// Create a guard that drains and poisons execution if a borrowed decoding scope unwinds.
    pub(crate) fn unwind_scope(&self) -> PatternUnwind { PatternUnwind(Rc::clone(&self.state)) }
    /// Retire outstanding work and poison the owner after a matrix borrow-scope failure.
    pub(crate) fn abort_matrix(&mut self) {
        self.state.drain(); self.state.poison("owner decoding borrow scope unwound".into());
    }
    /// Report whether a fatal execution error has been recorded, not ordinary expiry.
    pub(crate) fn matrix_failed(&self) -> bool { self.state.fatal.borrow().is_some() }
    /// Panic after close (and, for execution state, after a fatal failure).
    fn require_open(&self) {
        assert!(!self.closed, "decoding execution client is closed"); self.state.require_open();
    }
    /// Require an idle/open execution phase before direct numerical mutation.
    fn numeric(&self) {
        self.require_open();
        assert!(!self.active && !self.matrix_active, "numerical mutation during decoding wave");
        assert!(self.state.phase.get() == Phase::Idle, "overlapping decoding dispatch");
    }
    /// Require idle, open execution before directly mutating caller-provided numerical scratch.
    pub(crate) fn require_local_numerics(&self) { self.numeric(); }
    /// Sample pixel-space row origins/deltas into values and validity flags.
    /// Widths/heights are pixels and stride is bytes; outputs are row-major.
    /// Validated buffers must remain borrowed until dispatch drains.
    pub(crate) fn sample_rows(&mut self, lane: &mut DecodeNumericalLane, pixels: BarryGray,
        width: i64, height: i64, stride: i64, origins: &[f64], deltas: &[f64], rows: i64,
        columns: i64, values: &mut [f64], valid: &mut [i64], deadline: f64) -> bool {
        self.numeric(); validate_image(pixels, width, height, stride);
        assert!(rows >= 0 && (1..=2048).contains(&columns));
        let total = product(rows, columns);
        assert!(origins.len() >= product(rows, 2) && deltas.len() >= product(rows, 2)
            && values.len() >= total && valid.len() >= total);
        dispatch(&self.state, lane, &mut self.helper_numeric, Numeric::Sample {
            pixels, width, height, stride, origins, deltas, columns,
            values: &mut values[..total], valid: &mut valid[..total] }, total, size(columns).min(256), deadline)
    }
    /// Compute source sample moments in fixed tiles, then fold partials in order.
    /// Only completed dispatch publishes the final three moments; expiry is reported false.
    pub(crate) fn source_moments(&mut self, lane: &mut DecodeNumericalLane, pixels: BarryGray,
        width: i64, height: i64, stride: i64, quad: &[f64], rows: i64, columns: i64,
        observed_only: bool, moments: &mut [f64], deadline: f64) -> bool {
        self.numeric(); validate_image(pixels, width, height, stride);
        assert!((2..=128).contains(&rows) && (2..=256).contains(&columns) && quad.len() >= 8 && moments.len() >= 3);
        let total = product(rows, columns);
        if !dispatch(&self.state, lane, &mut self.helper_numeric, Numeric::Moments {
            pixels, width, height, stride, quad, rows, columns, observed_only,
            partials: &mut self.partials[..total.div_ceil(256)] }, total, 256, deadline) { return false; }
        let mut sum = [0.; 3];
        for partial in &self.partials[..total.div_ceil(256)] {
            for component in 0..3 { sum[component] += partial[component]; }
        }
        moments[..3].copy_from_slice(&sum); true
    }
    /// Evaluate guard positions/widths against the supplied profile into errors and amplitudes.
    /// Profile coordinates are sample units; output spans belong to the caller until dispatch returns.
    pub fn guard_scores(&mut self, lane: &mut DecodeNumericalLane, profile: &[f64], count: i64,
        kind: i64, positions: &[f64], widths: &[f64], candidates: i64, minimum_amplitude: f64,
        maximum_amplitude: f64, errors: &mut [f64], amplitudes: &mut [f64], deadline: f64) -> bool {
        self.numeric();
        assert!((1..=2048).contains(&count) && (0..=2).contains(&kind) && profile.len() >= size(count));
        let total = size(candidates);
        assert!(positions.len() >= total && widths.len() >= total && errors.len() >= total && amplitudes.len() >= total);
        dispatch(&self.state, lane, &mut self.helper_numeric, Numeric::Guard { profile, count, kind, positions, widths,
            minimum: minimum_amplitude, maximum: maximum_amplitude, errors: &mut errors[..total],
            amplitudes: &mut amplitudes[..total] }, total, 16, deadline)
    }
    /// Produce 28-sample binary32 digit observations and energies for selected warps.
    /// Digits are four or six per side; warp hypotheses occupy the fixed 13-warp layout.
    pub fn digit_observations(&mut self, lane: &mut DecodeNumericalLane, profile: &[f64], count: i64,
        envelope: &[f64], envelope_offset: i64, side: i64, digits: i64, first_warp: i64,
        warp_count: i64, observed: &mut [f32], energies: &mut [f32], deadline: f64) -> bool {
        self.numeric();
        assert!((digits == 4 || digits == 6) && (0..=1).contains(&side) && first_warp >= 0
            && warp_count >= 0 && first_warp <= 13 && warp_count <= 13 - first_warp
            && (1..=2048).contains(&count) && profile.len() >= size(count));
        let total = product(warp_count, digits);
        assert!(envelope_offset >= 0 && size(envelope_offset).checked_add(8).is_some_and(|n| envelope.len() >= n)
            && observed.len() >= total * 28 && energies.len() >= total);
        dispatch(&self.state, lane, &mut self.helper_numeric, Numeric::Observations {
            profile, count, envelope, offset: envelope_offset, side, digits, first_warp,
            observed: &mut observed[..total * 28], energies: &mut energies[..total] }, total, 1, deadline)
    }
    /// Correlate observations against retained digit models, preserving per-model reduction order.
    /// Screen mode emits observation scores; full mode writes the fixed model-cost layout.
    pub fn digit_correlations(&mut self, lane: &mut DecodeNumericalLane, observed: &[f32],
        energies: &[f32], observations: i64, digits: i64, side: i64, screen: bool,
        first_warp: i64, minimum_amplitude: f64, maximum_amplitude: f64,
        scores: &mut [f32], deadline: f64) -> bool {
        self.numeric();
        assert!((digits == 4 || digits == 6) && (0..=1).contains(&side) && (0..=78).contains(&observations)
            && (0..=13).contains(&first_warp) && (observations == 0 || first_warp + (observations - 1) / digits < 13));
        let n = size(observations);
        assert!(observed.len() >= n * 28 && energies.len() >= n && scores.len() >= if screen { n } else { 37440 });
        let total = if screen { n } else if n > 0 { 18720 } else { 0 };
        let base = if screen { 0 } else { size(side) * 18720 };
        dispatch(&self.state, lane, &mut self.helper_numeric, Numeric::Correlations {
            observed, energies, observations, digits, side, screen, first_warp,
            minimum: minimum_amplitude as f32, maximum: maximum_amplitude as f32,
            scores: &mut scores[base..base + total], output_base: base }, total, if screen { 1 } else { 128 }, deadline)
    }
    /// Sample directional seed-cell features and intensity changes into caller-provided outputs.
    pub(crate) fn seed_features(&mut self, lane: &mut DecodeNumericalLane, pixels: BarryGray,
        width: i64, height: i64, stride: i64, forward: bool, first_cell: i64, cell_count: i64,
        cols: i64, rows: i64, nx: i64, ny: i64, features: &mut [f64], changes: &mut [i64], deadline: f64) -> bool {
        self.numeric(); validate_image(pixels, width, height, stride);
        assert!(width >= 3 && height >= 3 && cols >= 1 && rows >= 1 && (1..=8).contains(&nx)
            && (1..=8).contains(&ny) && first_cell >= 0 && cell_count >= 0);
        let total = size(cell_count);
        assert!(size(first_cell).checked_add(total).is_some_and(|n| n <= product(cols, rows))
            && features.len() >= product(cell_count, 3) && changes.len() >= product(cell_count, 2));
        dispatch(&self.state, lane, &mut self.helper_numeric, Numeric::Seeds { pixels, width, height, stride,
            forward, first_cell, cols, rows, nx, ny, features: &mut features[..total * 3],
            changes: &mut changes[..total * 2] }, total, 1, deadline)
    }
    /// Sample both flanks for up to 128 tracks, retaining per-sample validity separately.
    pub(crate) fn height_flanks(&mut self, lane: &mut DecodeNumericalLane, pixels: BarryGray,
        width: i64, height: i64, stride: i64, left_x: f64, left_y: f64, delta_x: f64,
        delta_y: f64, positions: &[i64], tracks: i64, values: &mut [f64], valid: &mut [i64], deadline: f64) -> bool {
        self.numeric(); validate_image(pixels, width, height, stride);
        assert!((0..=128).contains(&tracks));
        let total = size(tracks);
        assert!(positions.len() >= total && values.len() >= total * 10 && valid.len() >= total * 10);
        dispatch(&self.state, lane, &mut self.helper_numeric, Numeric::Flanks { pixels, width, height, stride,
            x: left_x, y: left_y, dx: delta_x, dy: delta_y, positions, values: &mut values[..total * 10],
            valid: &mut valid[..total * 10] }, total, 1, deadline)
    }
    /// Compact candidate guards subject to maximum_error while retaining corresponding amplitudes
    /// and geometry. Returns the surviving count, or the algorithm's deadline sentinel.
    pub fn guard_candidates(&mut self, scores: &mut [f64], amplitudes: &mut [f64],
        positions: &mut [f64], widths: &mut [f64], count: i64, maximum_error: f64, deadline: f64) -> i64 {
        self.numeric();
        assert!((0..=36864).contains(&count) && !maximum_error.is_nan(), "invalid guard candidate layout");
        let total = size(count);
        assert!(scores.len() >= total && amplitudes.len() >= total && positions.len() >= total
            && widths.len() >= total, "short guard candidate buffers");
        algorithm::barry_core__dn_guard_candidates(scores, amplitudes, positions, widths, count, maximum_error, deadline)
    }
    /// Stably order score indices with caller-provided merge scratch.
    /// NaN scores are rejected; false indicates the original deadline was reached.
    pub fn stable_order(&mut self, scores: &[f64], count: i64, indices: &mut [i64], work: &mut [i64], deadline: f64) -> bool {
        self.numeric(); let n = size(count);
        assert!(scores.len() >= n && indices.len() >= n && work.len() >= n);
        for (i, score) in scores[..n].iter().enumerate() {
            if i % 256 == 0 && perf_counter() >= deadline { return false; }
            assert!(!score.is_nan(), "NaN is not supported by stable_order");
        }
        algorithm::barry_core__dn_order(scores, indices, work, count, deadline)
    }
    /// Prepare five threshold/run evidence records from one profile span.
    /// The retained preparation scratch and record borrows cannot be mutated by another wave.
    pub fn run_evidence(&mut self, records: &RecordPool, lane: &mut DecodeNumericalLane,
        preparation: &mut DecodeEvidencePreparation, profile: &[f64], count: i64,
        nominal_count: i64, start: i64, stop: i64, inputs: RunInputSlots,
        run_limit: i64, deadline: f64) -> bool {
        self.numeric();
        assert!((0..=2048).contains(&count) && start >= 0 && stop >= start && stop <= count
            && profile.len() >= size(count) && (1..=2048).contains(&nominal_count) && inputs.len() == 5);
        assert!(preparation.ordered.len() >= 2048 && preparation.prefix.len() >= 2048
            && preparation.black.len() >= 2048 && preparation.white.len() >= 2048, "short evidence preparation storage");
        let mut rows = std::array::from_fn::<_, 5, _>(|i| inputs.get(records, i as i64).borrow_mut());
        for row in &mut rows {
            assert!(row.threshold.len() >= 2048 && row.runs.len() >= size(run_limit)
                && row.reverse_runs.len() >= size(run_limit) && row.edges.len() > size(run_limit));
            row.complete = false; row.count = 0; row.first_black = false;
        }
        let n = stop - start;
        if !preparation.prepare(profile, nominal_count, start, n, deadline) { return false; }
        let mut counts = [0; 5]; let mut first_blacks = [false; 5];
        if preparation.enabled {
            let mut outputs = rows.each_mut().map(|row| &mut **row);
            if !dispatch(&self.state, lane, &mut self.helper_numeric, Numeric::Runs {
                profile, start, count: n, black: &preparation.black, white: &preparation.white,
                prefix: &preparation.prefix, low: preparation.low, high: preparation.high,
                window: preparation.window, run_limit, outputs: &mut outputs, counts: &mut counts,
                first_blacks: &mut first_blacks }, 5, 1, deadline) { return false; }
        }
        if perf_counter() >= deadline { return false; }
        for (mode, row) in rows.iter_mut().enumerate() {
            row.count = counts[mode]; row.first_black = first_blacks[mode]; row.complete = true;
        }
        true
    }
    /// Admit a 50-leaf pattern wave from five evidence records and snapshot requested formats.
    /// Evidence stays borrowed until end_patterns; no overlapping numerical or matrix wave is allowed.
    pub fn begin_patterns(&mut self, records: &RecordPool, wave: &mut DecodeRunWave, inputs: RunInputSlots,
        retail_subtypes: EanUpcSubtypeSet, itf_options: ItfOptions, deadline: f64) {
        let _unwind = self.unwind_scope(); self.numeric();
        assert!(inputs.len() == 5, "pattern waves require five evidence records");
        assert!(wave.families.len() == 50 && wave.thresholds.len() == 50 && wave.reverse_flags.len() == 50
            && wave.counts.len() == 50 && wave.first_blacks.len() == 50 && wave.states.len() == 50
            && wave.results.len() == 50, "invalid pattern wave layout");
        wave.reset(records);
        self.pattern_requested = self.requested;
        self.pattern_subtypes = retail_subtypes;
        self.pattern_itf = itf_options;
        for task in 0..50 {
            let family = (task / 10) as i64;
            if !super::pattern_family_enabled(family, self.pattern_requested, itf_options) {
                wave.results.get(records, task as i64).borrow_mut().complete = true;
                self.state.states[task].set(COMPLETE);
                wave.states[task] = COMPLETE as i64;
                continue;
            }
            let row = inputs.get(records, (task % 10 / 2) as i64).borrow();
            assert!(wave.families[task] == (task / 10) as i64 && wave.thresholds[task] == (task % 10 / 2) as i64
                && wave.reverse_flags[task] == (task % 2) as i64, "invalid logical pattern task");
            let valid = row.admits_pattern(family, self.pattern_requested, itf_options);
            let first_black = if task % 2 == 1 && row.count % 2 == 0 { !row.first_black } else { row.first_black };
            self.counts[task] = row.count; self.first_blacks[task] = first_black;
            let state = if valid {
                wave.counts[task] = row.count; wave.first_blacks[task] = i64::from(first_black); QUEUED
            } else { wave.results.get(records, task as i64).borrow_mut().complete = true; COMPLETE };
            self.state.states[task].set(state); wave.states[task] = state as i64;
        }
        self.inputs = Some(inputs); self.deadline = deadline; self.active = true;
        self.state.jobs.set(50); self.state.phase.set(Phase::Patterns);
    }
    /// Copy terminal states for one family into the public wave; report whether all leaves completed.
    fn publish_family(&self, wave: &mut DecodeRunWave, family: usize) -> bool {
        let mut complete = true;
        for id in family * 10..family * 10 + 10 {
            let state = self.state.states[id].get(); wave.states[id] = state as i64;
            complete &= state == COMPLETE;
        }
        complete
    }
    /// Drive/wait for one of five pattern families and publish completed leaves.
    /// False means the family is incomplete; completed leaves survive deadline expiry.
    pub fn await_patterns(&mut self, records: &RecordPool, caller: &mut DecodePatternLane,
        wave: &mut DecodeRunWave, family: i64) -> bool {
        let _unwind = self.unwind_scope(); self.require_open();
        assert!(self.active, "inactive pattern wave"); assert!((0..=4).contains(&family), "unknown pattern family");
        let family = size(family);
        if perf_counter() >= self.deadline {
            self.state.expire();
            return self.publish_family(wave, family);
        }
        if !(family * 10..family * 10 + 10).any(|i| self.state.states[i].get() == QUEUED) {
            return self.publish_family(wave, family);
        }
        let inputs = self.inputs.expect("missing pattern inputs");
        let rows = std::array::from_fn::<_, 5, _>(|i| inputs.get(records, i as i64).borrow());
        let mut outputs = std::array::from_fn::<_, 10, _>(|i|
            wave.results.get(records, (family * 10 + i) as i64).borrow_mut());
        let mut next = family * 10;
        let mut tasks = outputs.each_mut().map(|output| {
            let id = next; next += 1;
            let row = &rows[id % 10 / 2];
            let runs = if id % 2 == 0 { &row.runs[..] } else { &row.reverse_runs[..] };
            let state = self.state.states[id].get();
            if state == QUEUED { self.state.states[id].set(RUNNING); }
            PatternTask { runs, output: &mut **output, count: self.counts[id],
                first_black: self.first_blacks[id], state }
        });
        let queued = tasks.iter().filter(|task| task.state == QUEUED).count();
        let deadline = self.deadline;
        let requested = self.pattern_requested;
        let retail_subtypes = self.pattern_subtypes;
        let itf_options = self.pattern_itf;
        if queued == 1 || self.state.participants == 1 {
            let _active = self.state.metrics.enter();
            let outcome = catch_unwind(AssertUnwindSafe(||
                run_patterns(caller, &mut tasks, family as i64, deadline, requested, retail_subtypes, itf_options)));
            if let Err(failure) = outcome {
                self.state.failure(&*failure); std::panic::resume_unwind(failure);
            }
        } else {
            let middle = tasks.iter().enumerate().filter(|(_, task)| task.state == QUEUED)
                .nth(queued.div_ceil(2) - 1).expect("missing admitted pattern").0 + 1;
            let (owner_tasks, helper_tasks) = tasks.split_at_mut(middle);
            let helper = self.helper_patterns.as_mut().expect("missing configured pattern helper");
            // One scoped helper allocation/barrier for the requested family;
            // lower-priority families stay descriptors, cancellable for free.
            pair(&self.state,
                || run_patterns(caller, owner_tasks, family as i64, deadline, requested, retail_subtypes, itf_options),
                || run_patterns(helper, helper_tasks, family as i64, deadline, requested, retail_subtypes, itf_options));
        }
        for (offset, task) in tasks.iter().enumerate() {
            self.state.states[family * 10 + offset].set(task.state);
        }
        if perf_counter() >= self.deadline { self.state.expire(); }
        self.publish_family(wave, family)
    }
    /// Retire the pattern wave and release its evidence borrow.
    /// With cancel_pending, queued leaves are cancelled rather than decoded; completed
    /// results remain publishable. Repeated retirement is harmless when inactive.
    pub fn end_patterns(&mut self, records: &RecordPool, caller: &mut DecodePatternLane,
        wave: &mut DecodeRunWave, cancel_pending: bool) {
        let _unwind = self.unwind_scope(); self.require_open();
        if !self.active { return; }
        if !cancel_pending { for family in 0..5 { self.await_patterns(records, caller, wave, family); } }
        self.state.drain(); self.inputs = None; self.active = false; self.state.require_healthy();
        for family in 0..5 { self.publish_family(wave, family); }
    }
    /// Admit up to 128 matrix jobs using the frame dimensions and original deadline.
    /// Snapshots region/known-source metadata; pixels remain borrowed until wave retirement.
    pub fn begin_matrix(&mut self, records: &RecordPool, wave: &mut MatrixJobWave,
        pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64) {
        let _unwind = self.unwind_scope(); self.numeric();
        assert!((0..=128).contains(&wave.count) && wave.regions.len() == 128 && wave.results.len() == 128
            && wave.states.len() == 128 && wave.families.len() == 128 && wave.admit_until.len() == 128,
            "invalid matrix wave layout");
        assert!(wave.admit_until.iter().all(|value| !value.is_nan()), "NaN matrix source admission");
        wave.validate_known_sources();
        validate_image(pixels, width, height, stride);
        let count = size(wave.count);
        self.matrix_requested = self.requested;
        self.matrix_qr_subtypes = wave.qr_subtypes;
        for id in 0..count {
            assert!((0..=1).contains(&wave.families[id]), "unsupported matrix family");
            let region = wave.regions.get(records, id as i64).borrow();
            let output = wave.results.get(records, id as i64).borrow();
            assert!(region.corners.len() == 8 && output.corners.len() == 8
                && output.qr_warp.len() == 98 && output.dm_payload.len() == 4096, "invalid matrix descriptor");
            let mut corners = [0.; 8]; corners.copy_from_slice(&region.corners);
            assert!(corners.iter().all(|x| x.is_finite()), "nonfinite matrix descriptor");
            self.matrix_inputs[id] = MatrixInput { corners, family: wave.families[id], rows: region.matrix_rows,
                columns: region.matrix_columns, size: region.matrix_size, origin: region.matrix_origin,
                qr_subtypes: region.qr_subtypes,
                polarity: region.matrix_polarity, threshold: region.matrix_threshold, contrast: region.matrix_contrast,
                error: region.matrix_error, admit_until: wave.admit_until[id] };
        }
        for id in 0..count {
            let mut result = wave.results.get(records, id as i64).borrow_mut();
            result.reset();
            let enabled = self.matrix_requested.has_qr() || self.matrix_requested.has_datamatrix();
            result.complete = !enabled;
            let state = if enabled { QUEUED } else { COMPLETE };
            wave.states[id] = state as i64; self.state.states[id].set(state);
        }
        self.deadline = deadline; self.dimensions = (width, height, stride); self.matrix_count = count;
        self.matrix_active = true; self.state.jobs.set(count); self.state.phase.set(Phase::Matrix);
    }
    /// Publish one matrix job state and report whether it is complete.
    fn publish_matrix(&self, wave: &mut MatrixJobWave, id: usize) -> bool {
        let state = self.state.states[id].get(); wave.states[id] = state as i64; state == COMPLETE
    }
    /// Drive/wait for a matrix job and publish only its completed result.
    /// The index must address the active wave. Expiry cancels unclaimed work without
    /// turning a partially written frontend into an accepted result.
    pub fn await_matrix(&mut self, records: &RecordPool, caller: &mut QRFrontend,
        dm: &mut DataMatrixFrontend, wave: &mut MatrixJobWave, image: MatrixImage<'_>, index: i64) -> bool {
        let _unwind = self.unwind_scope(); self.require_open();
        assert!(self.matrix_active, "inactive matrix wave");
        assert!(index >= 0 && index < wave.count, "invalid matrix job index");
        let index = size(index); assert!(index < self.matrix_count, "invalid matrix job index");
        if perf_counter() >= self.deadline { self.state.expire(); }
        if self.state.states[index].get() != QUEUED { return self.publish_matrix(wave, index); }
        validate_image(image.pixels, image.width, image.height, image.stride);
        assert!(self.dimensions == (image.width, image.height, image.stride), "matrix image dimensions changed during decoding wave");
        let next = if self.state.participants > 1 {
            (index + 1..self.matrix_count).find(|&i| self.state.states[i].get() == QUEUED)
        } else { None };
        let input = self.matrix_inputs[index]; input.region(&mut self.matrix_region);
        self.state.states[index].set(RUNNING);
        let mut output = wave.results.get(records, index as i64).borrow_mut();
        let deadline = self.deadline;
        let requested = self.matrix_requested;
        let qr_subtypes = self.matrix_qr_subtypes;
        let corners = &wave.known_corners[..]; let identities = &wave.known_identities[..];
        let warps = &wave.known_warps[..]; let known_count = wave.known_count;
        if let Some(other) = next {
            self.state.states[other].set(RUNNING);
            let mut other_output = wave.results.get(records, other as i64).borrow_mut();
            let other_output = &mut *other_output;
            let other_input = self.matrix_inputs[other];
            let helper = self.helper_matrix.as_mut().expect("missing configured matrix helper");
            let region = &self.matrix_region;
            let (a, b) = pair(&self.state,
                || execute_matrix(records, caller, dm, region, input, &mut output, image,
                    corners, identities, warps, known_count, deadline, requested, qr_subtypes),
                || helper.execute(other_input, other_output, image, corners, identities, warps,
                    known_count, deadline, requested, qr_subtypes));
            self.state.states[index].set(a); self.state.states[other].set(b);
        } else {
            let _active = self.state.metrics.enter();
            let outcome = catch_unwind(AssertUnwindSafe(|| execute_matrix(records, caller, dm,
                &self.matrix_region, input, &mut output, image, corners, identities, warps,
                known_count, deadline, requested, qr_subtypes)));
            match outcome {
                Ok(state) => self.state.states[index].set(state),
                Err(failure) => { self.state.failure(&*failure); std::panic::resume_unwind(failure); }
            }
        }
        if perf_counter() >= self.deadline { self.state.expire(); }
        self.publish_matrix(wave, index)
    }
    /// Retire all matrix readers before releasing borrowed pixels.
    /// Finishing pending portable jobs requires an image; cancellation needs no image
    /// and does not execute queued recognition. Completed result slots remain in their pools.
    pub fn end_matrix(&mut self, records: &RecordPool, caller: &mut QRFrontend,
        dm: &mut DataMatrixFrontend, wave: &mut MatrixJobWave, image: Option<MatrixImage<'_>>, cancel_pending: bool) {
        let _unwind = self.unwind_scope();
        if !self.matrix_active { return; }
        let outcome = catch_unwind(AssertUnwindSafe(|| {
            if !cancel_pending {
                let image = image.expect("matrix image required to finish pending decoding jobs");
                for id in 0..self.matrix_count { self.await_matrix(records, caller, dm, wave, image, id as i64); }
            }
        }));
        self.state.drain(); self.matrix_active = false;
        caller.clear_known_sources();
        if let Some(helper) = self.helper_matrix.as_mut() { helper.qr.clear_known_sources(); }
        if let Err(failure) = outcome { std::panic::resume_unwind(failure); }
        self.state.require_healthy();
        for id in 0..self.matrix_count { self.publish_matrix(wave, id); }
    }
    /// Retire pending execution and mark this object closed; subsequent recognition is invalid.
    /// Retained outputs are separate from borrowed input lifetimes.
    pub fn close(&mut self) {
        self.state.drain(); self.inputs = None; self.active = false; self.matrix_active = false;
        if let Some(helper) = self.helper_matrix.as_mut() { helper.qr.clear_known_sources(); }
        self.closed = true;
    }
}
impl Drop for ExecutionClient { fn drop(&mut self) { self.close(); } }

struct PatternTask<'a> {
    runs: &'a [f64], output: &'a mut DecodeRunResult, count: i64,
    first_black: bool, state: u8,
}
/// Execute queued pattern leaves in family order, preserving completed results after expiry.
fn run_patterns(lane: &mut DecodePatternLane, tasks: &mut [PatternTask<'_>],
    family: i64, deadline: f64, requested: SymbologySet, retail_subtypes: EanUpcSubtypeSet,
    itf_options: ItfOptions) {
    for task in tasks {
        if task.state != QUEUED { continue; }
        if perf_counter() >= deadline { task.state = DEADLINE; continue; }
        lane.execute(task.runs, task.count, task.first_black, family, requested, retail_subtypes,
            itf_options, deadline, task.output);
        validate_pattern(task.output);
        // Finished leaves remain complete even if the clock expires afterward.
        task.state = if task.output.complete { COMPLETE } else { DEADLINE };
    }
}
struct KnownSources<'a>(&'a mut QRFrontend);
impl Drop for KnownSources<'_> { fn drop(&mut self) { self.0.clear_known_sources(); } }
/// Validate accepted linear labels/payload shape before publishing bounded result storage.
fn validate_pattern(result: &DecodeRunResult) {
    assert!(result.text.len() <= 256, "pattern UTF8 result exceeds bounded slot");
    let kind = match result.symbology.as_str() {
        "" => 0, "EAN_13" => 1, "EAN_8" => 2, "UPC_A" => 3, "UPC_E" => 4,
        "CODE_128" => 5, "CODE_39" => 6, "CODE_93" => 7, "ITF" => 8, "ITF_14" => 9,
        "IATA_2_OF_5" => 10,
        _ => panic!("unknown pattern symbology"),
    };
    if !result.accepted { return; }
    assert!(kind > 0, "accepted pattern has no symbology");
    let bytes = result.text.as_bytes();
    let valid = match kind {
        6 => (1..=64).contains(&bytes.len()) && bytes.iter().all(|&c| b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-. $/+%".contains(&c)),
        7 => (1..=120).contains(&bytes.len()) && bytes.is_ascii(),
        8 | 9 => {
            let digits = (2..=128).contains(&bytes.len()) && bytes.len() % 2 == 0 && bytes.iter().all(u8::is_ascii_digit);
            digits && (kind == 8 || (bytes.len() == 14 && bytes.iter().enumerate()
                .map(|(i, &digit)| (digit - b'0') as usize * if i % 2 == 0 { 3 } else { 1 }).sum::<usize>() % 10 == 0))
        }
        10 => (1..=81).contains(&bytes.len()) && bytes.iter().all(u8::is_ascii_digit),
        _ => true,
    };
    assert!(valid, "invalid linear pattern text");
}
/// Validate finite accepted matrix geometry, payload bounds and family-specific warp state.
fn validate_matrix(result: &MatrixJobResult) {
    if !result.accepted { return; }
    assert!(result.text.len() <= 8192 && result.fit_error.is_finite() && result.fit_error >= 0., "invalid matrix result");
    assert!(result.corners[..8].iter().all(|x| x.is_finite()), "nonfinite matrix result corners");
    if result.family == 0 { assert!(result.qr_warp[..98].iter().all(|x| x.is_finite()), "nonfinite matrix result warp"); }
    else { assert!(result.family == 1 && (0..=4096).contains(&result.dm_payload_length), "invalid DM matrix result"); }
}
/// Borrow-scope guard that retires work and poisons execution during unwinding.
pub(crate) struct PatternUnwind(Rc<ExecutionState>);
impl Drop for PatternUnwind {
    /// Retire the scope/resource on every exit, including unwind, before borrowed state can escape.
    fn drop(&mut self) {
        if std::thread::panicking() {
            self.0.drain(); self.0.poison("owner decoding borrow scope unwound".into());
        }
    }
}

