// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Single-participant execution backend with the same wave lifecycle as helpers.
//! Pattern and matrix work is lazy until awaited. Cancellation drops queued work
//! without borrowing image data; completed leaves remain publishable on expiry.
//! Scopes drain pending work during unwind and poison the owner before reuse.

//! Serial execution of the maintained scalar leaves, with no published borrows.
//!
//! Only record indices and primitive descriptors survive begin/await boundaries.
//! The lifecycle shared with the owner contains no algorithm objects or pixels.
use super::MatrixImage;
use crate::algorithm::{self, BarryGray, CNNRegion, DataMatrixFrontend,
    DecodeEvidencePreparation, DecodeNumericalLane, DecodePatternLane,
    DecodeRunResult, DecodeRunWave, MatrixJobResult, MatrixJobWave, QRFrontend,
    RecordPool, RunInputSlots};
#[cfg(all(target_arch = "wasm32", not(feature = "wasm-threads")))]
use crate::algorithm::{DecodeNumerics, PortableWorkspace, RegionDecoderKernel};
use crate::clock::perf_counter;
use crate::options::{EanUpcSubtypeSet, ExecutionInfo, FrameMode, ItfOptions, QrSubtypeSet, SymbologySet};
use std::cell::{Cell, RefCell};
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::rc::Rc;
use std::sync::{Arc, atomic::Ordering};
#[path = "portable_frame.rs"]
mod portable_frame;
pub use portable_frame::FrameClient;
#[cfg(all(target_arch = "wasm32", not(feature = "wasm-threads")))]
pub use portable_frame::LocalizationScope;
use portable_frame::CallMetrics;

const CAPACITY: usize = 2048;
const QUEUED: u8 = 0;
const RUNNING: u8 = 1;
const COMPLETE: u8 = 2;
const CANCELLED: u8 = 3;
const DEADLINE: u8 = 4;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Phase { Idle, Numeric, Patterns, Matrix }

struct ExecutionState {
    shutdown: Cell<bool>,
    fatal: RefCell<Option<String>>,
    bound: Cell<bool>,
    in_call: Cell<bool>,
    phase: Cell<Phase>,
    jobs: Cell<usize>,
    states: [Cell<u8>; 128],
    metrics: Arc<CallMetrics>, sources: FrameClient,
    frame: Cell<Option<FrameMode>>,
}
impl ExecutionState {
    /// Panic after close (and, for execution state, after a fatal failure).
    fn require_open(&self) {
        assert!(!self.shutdown.get(), "decoding execution is closed");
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
            if state.get() == QUEUED { state.set(CANCELLED); }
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

// Identical logical tiles and admission checks to native dispatch. Rust's
// transient mutable slices provide the disjoint-span authority in this runtime.
/// Execute a bounded numerical wave and drain every claimed tile before returning.
/// The original deadline limits new claims; completed tiles are not recomputed on expiry.
fn dispatch(state: &Rc<ExecutionState>, total: usize, tile: usize, deadline: f64,
    mut execute: impl FnMut(usize, usize) -> bool) -> bool {
    assert!(tile > 0);
    state.phase.set(Phase::Numeric);
    struct Drain(Rc<ExecutionState>);
    impl Drop for Drain {
        /// Retire the scope/resource on every exit, including unwind, before borrowed state can escape.
        fn drop(&mut self) {
            self.0.drain();
            if std::thread::panicking() {
                self.0.poison("owner decoding borrow scope unwound".into());
            }
        }
    }
    let _drain = Drain(Rc::clone(state));
    let mut base = 0;
    while base < total {
        if perf_counter() >= deadline { return false; }
        let stop = total.min(base.saturating_add(CAPACITY * tile));
        let mut complete = true;
        for first in (base..stop).step_by(tile) {
            if perf_counter() >= deadline { return false; }
            let _active = state.metrics.enter();
            match catch_unwind(AssertUnwindSafe(|| execute(first, (first + tile).min(stop)))) {
                Ok(finished) => complete &= finished,
                Err(failure) => {
                    state.failure(&*failure);
                    state.require_healthy();
                }
            }
        }
        if !complete { return false; }
        base = stop;
    }
    perf_counter() < deadline
}

/// Scanner-scoped execution registration; callers must retire it before helper-pool shutdown.
pub struct ExecutionOwner { state: Rc<ExecutionState>, available_cpus: usize }
impl ExecutionOwner {
    /// Register an execution owner with the requested participant count, including the caller.
    /// Invalid counts/backend capacity or failed helper setup are rejected before recognition.
    pub fn new(participants: usize) -> Self {
        assert_eq!(participants, 1, "serial execution has exactly one participant");
        let available_cpus = super::source::observed_available_cpus()
            .expect("observed CPU availability query failed");
        let _ = perf_counter();
        let metrics = Arc::new(CallMetrics::new(1, || 0));
        Self { available_cpus, state: Rc::new(ExecutionState {
            shutdown: Cell::new(false), fatal: RefCell::new(None), bound: Cell::new(false),
            in_call: Cell::new(false), phase: Cell::new(Phase::Idle), jobs: Cell::new(0),
            states: std::array::from_fn(|_| Cell::new(CANCELLED)),
            sources: FrameClient::new(
                Arc::clone(&metrics),
                #[cfg(all(target_arch = "wasm32", feature = "wasm-threads"))]
                0,
            ), metrics, frame: Cell::new(None),
        }) }
    }
    /// Return the participant capacity observed by this execution backend.
    pub fn available_participants() -> usize { 1 }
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
        ExecutionInfo { available_cpus: self.available_cpus, participant_limit: 1, pool_helpers: 0,
            participants_used: usize::from(self.state.metrics.used[0].load(Ordering::Acquire) != 0),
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
            struct Root(FrameClient);
            impl Drop for Root {
                /// Retire the scope/resource on every exit, including unwind, before borrowed state can escape.
                fn drop(&mut self) { self.0.finish(std::thread::panicking()); }
            }
            let _root = Root(self.frame_client());
            body()
        })
    }
    /// Return a shared admission handle; it does not prolong any frame pixel borrow.
    pub fn frame_client(&self) -> FrameClient { self.state.sources.clone() }
    /// Attach frame sources and the workspace decoder to this owner; binding is exclusive.
    #[cfg(all(target_arch = "wasm32", not(feature = "wasm-threads")))]
    pub fn bind_workspace(&self, workspace: &mut PortableWorkspace) {
        workspace.attach_sources(self.frame_client());
        self.bind_decoder(&mut workspace.decoder);
    }
    /// Bind the decoder numerical backend to this owner, preserving its requested format set.
    #[cfg(all(target_arch = "wasm32", not(feature = "wasm-threads")))]
    pub fn bind_decoder(&self, decoder: &mut RegionDecoderKernel) {
        self.bind_numerics(&mut decoder.numerics);
    }
    /// Bind one unbound numerical backend; repeated binding or a closed owner panics.
    #[cfg(all(target_arch = "wasm32", not(feature = "wasm-threads")))]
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
        let client = ExecutionClient {
            state: Rc::clone(&self.state), active: false, matrix_active: false,
            inputs: None, counts: [0; 50], first_blacks: [false; 50],
            deadline: f64::INFINITY, matrix_count: 0, dimensions: (0, 0, 0),
            matrix_inputs: vec![MatrixInput::EMPTY; 128].into_boxed_slice(),
            matrix_region: CNNRegion::new(), partials: [[0.; 3]; 128], closed: false,
            requested: SymbologySet::ALL, pattern_requested: SymbologySet::ALL,
            matrix_requested: SymbologySet::ALL, pattern_subtypes: EanUpcSubtypeSet::ALL,
            matrix_qr_subtypes: QrSubtypeSet::ALL,
            pattern_itf: ItfOptions::default(),
        };
        assert!(!self.state.bound.replace(true), "executor already bound");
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
                self.0.drain();
                self.0.in_call.set(false);
                if std::thread::panicking() {
                    self.0.poison("owner decoding call unwound".into());
                }
            }
        }
        let scope = Scope(&self.state);
        let result = body();
        drop(scope);
        self.state.require_healthy();
        result
    }
    /// Retire pending execution and mark this object closed; subsequent recognition is invalid.
    /// Retained outputs are separate from borrowed input lifetimes.
    pub fn close(&mut self) {
        self.state.shutdown.set(true);
        self.state.drain();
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
    const EMPTY: Self = Self { corners: [0.; 8], family: 0, rows: 0, columns: 0,
        size: 0, origin: 0, qr_subtypes: QrSubtypeSet::EMPTY, polarity: 0, threshold: 127.5, contrast: 255., error: 0.,
        admit_until: f64::INFINITY };
    /// Copy retained matrix input metadata into the lane-local region before frontend execution.
    fn region(self, region: &mut CNNRegion) {
        region.corners[..8].copy_from_slice(&self.corners);
        region.matrix_family = self.family;
        region.matrix_rows = self.rows;
        region.matrix_columns = self.columns;
        region.matrix_size = self.size;
        region.qr_subtypes = self.qr_subtypes;
        region.matrix_origin = self.origin;
        region.matrix_polarity = self.polarity;
        region.matrix_threshold = self.threshold;
        region.matrix_contrast = self.contrast;
        region.matrix_error = self.error;
    }
}

/// Exclusive bound numerical client with retained job metadata and helper lanes.
pub struct ExecutionClient {
    state: Rc<ExecutionState>, active: bool, matrix_active: bool,
    inputs: Option<RunInputSlots>, counts: [i64; 50], first_blacks: [bool; 50],
    deadline: f64, matrix_count: usize, dimensions: (i64, i64, i64),
    matrix_inputs: Box<[MatrixInput]>, matrix_region: CNNRegion,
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
    #[cfg(all(target_arch = "wasm32", not(feature = "wasm-threads")))]
    pub(crate) fn abort_matrix(&mut self) {
        self.state.drain();
        self.state.poison("owner decoding borrow scope unwound".into());
    }
    /// Report whether a fatal execution error has been recorded, not ordinary expiry.
    pub(crate) fn matrix_failed(&self) -> bool { self.state.fatal.borrow().is_some() }
    /// Panic after close (and, for execution state, after a fatal failure).
    fn require_open(&self) {
        assert!(!self.closed, "decoding execution client is closed");
        self.state.require_open();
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
        self.numeric();
        validate_image(pixels, width, height, stride);
        assert!(rows >= 0 && (1..=2048).contains(&columns));
        let total = product(rows, columns);
        assert!(origins.len() >= product(rows, 2) && deltas.len() >= product(rows, 2)
            && values.len() >= total && valid.len() >= total);
        dispatch(&self.state, total, size(columns).min(256), deadline, |first, stop| {
            lane.sample_span(pixels, width, height, stride, origins, deltas, columns,
                first as i64, stop as i64, first as i64,
                &mut values[first..stop], &mut valid[first..stop]);
            true
        })
    }
    /// Compute source sample moments in fixed tiles, then fold partials in order.
    /// Only completed dispatch publishes the final three moments; expiry is reported false.
    pub(crate) fn source_moments(&mut self, lane: &mut DecodeNumericalLane, pixels: BarryGray,
        width: i64, height: i64, stride: i64, quad: &[f64], rows: i64, columns: i64,
        observed_only: bool, moments: &mut [f64], deadline: f64) -> bool {
        self.numeric();
        validate_image(pixels, width, height, stride);
        assert!((2..=128).contains(&rows) && (2..=256).contains(&columns)
            && quad.len() >= 8 && moments.len() >= 3);
        let total = product(rows, columns);
        let partials = &mut self.partials;
        if !dispatch(&self.state, total, 256, deadline, |first, stop| {
            lane.moment_span(pixels, width, height, stride, quad, rows, columns,
                observed_only, first as i64, stop as i64, &mut partials[first / 256], deadline)
        }) { return false; }
        let mut sum = [0.; 3];
        for partial in &self.partials[..total.div_ceil(256)] {
            for component in 0..3 { sum[component] += partial[component]; }
        }
        moments[..3].copy_from_slice(&sum);
        true
    }
    /// Evaluate guard positions/widths against the supplied profile into errors and amplitudes.
    /// Profile coordinates are sample units; output spans belong to the caller until dispatch returns.
    #[cfg(all(target_arch = "wasm32", not(feature = "wasm-threads")))]
    pub fn guard_scores(&mut self, lane: &mut DecodeNumericalLane, profile: &[f64],
        count: i64, kind: i64, positions: &[f64], widths: &[f64], candidates: i64,
        minimum_amplitude: f64, maximum_amplitude: f64, errors: &mut [f64],
        amplitudes: &mut [f64], deadline: f64) -> bool {
        self.numeric();
        assert!((1..=2048).contains(&count) && (0..=2).contains(&kind) && profile.len() >= size(count));
        let total = size(candidates);
        assert!(positions.len() >= total && widths.len() >= total
            && errors.len() >= total && amplitudes.len() >= total);
        dispatch(&self.state, total, 16, deadline, |first, stop| {
            lane.guard_span(profile, count, kind, positions, widths, first as i64,
                stop as i64, first as i64, minimum_amplitude, maximum_amplitude,
                &mut errors[first..stop], &mut amplitudes[first..stop]);
            true
        })
    }
    /// Produce 28-sample binary32 digit observations and energies for selected warps.
    /// Digits are four or six per side; warp hypotheses occupy the fixed 13-warp layout.
    #[cfg(all(target_arch = "wasm32", not(feature = "wasm-threads")))]
    pub fn digit_observations(&mut self, lane: &mut DecodeNumericalLane, profile: &[f64],
        count: i64, envelope: &[f64], envelope_offset: i64, side: i64, digits: i64,
        first_warp: i64, warp_count: i64, observed: &mut [f32], energies: &mut [f32],
        deadline: f64) -> bool {
        self.numeric();
        assert!((digits == 4 || digits == 6) && (0..=1).contains(&side)
            && first_warp >= 0 && warp_count >= 0 && first_warp <= 13
            && warp_count <= 13 - first_warp && (1..=2048).contains(&count)
            && profile.len() >= size(count));
        let total = product(warp_count, digits);
        assert!(envelope_offset >= 0 && size(envelope_offset).checked_add(8).is_some_and(|n| envelope.len() >= n)
            && observed.len() >= total * 28 && energies.len() >= total);
        dispatch(&self.state, total, 1, deadline, |first, stop| {
            lane.observation_span(profile, count, envelope, envelope_offset, side, digits,
                first_warp, first as i64, stop as i64, first as i64,
                &mut observed[first * 28..stop * 28], &mut energies[first..stop]);
            true
        })
    }
    /// Correlate observations against retained digit models, preserving per-model reduction order.
    /// Screen mode emits observation scores; full mode writes the fixed model-cost layout.
    #[cfg(all(target_arch = "wasm32", not(feature = "wasm-threads")))]
    pub fn digit_correlations(&mut self, lane: &mut DecodeNumericalLane, observed: &[f32],
        energies: &[f32], observations: i64, digits: i64, side: i64, screen: bool,
        first_warp: i64, minimum_amplitude: f64, maximum_amplitude: f64,
        scores: &mut [f32], deadline: f64) -> bool {
        self.numeric();
        assert!((digits == 4 || digits == 6) && (0..=1).contains(&side)
            && (0..=78).contains(&observations) && (0..=13).contains(&first_warp)
            && (observations == 0 || first_warp + (observations - 1) / digits < 13));
        let n = size(observations);
        assert!(observed.len() >= n * 28 && energies.len() >= n
            && scores.len() >= if screen { n } else { 37440 });
        let total = if screen { n } else if n > 0 { 18720 } else { 0 };
        let base = if screen { 0 } else { size(side) * 18720 };
        dispatch(&self.state, total, if screen { 1 } else { 128 }, deadline, |first, stop| {
            lane.correlation_span(observed, energies, digits, side, screen, first_warp,
                observations, first as i64, stop as i64, (base + first) as i64,
                minimum_amplitude as f32, maximum_amplitude as f32,
                &mut scores[base + first..base + stop]);
            true
        })
    }
    /// Sample directional seed-cell features and intensity changes into caller-provided outputs.
    #[cfg(all(target_arch = "wasm32", not(feature = "wasm-threads")))]
    pub(crate) fn seed_features(&mut self, lane: &mut DecodeNumericalLane, pixels: BarryGray,
        width: i64, height: i64, stride: i64, forward: bool, first_cell: i64, cell_count: i64,
        cols: i64, rows: i64, nx: i64, ny: i64, features: &mut [f64], changes: &mut [i64],
        deadline: f64) -> bool {
        self.numeric();
        validate_image(pixels, width, height, stride);
        assert!(width >= 3 && height >= 3 && cols >= 1 && rows >= 1 && (1..=8).contains(&nx)
            && (1..=8).contains(&ny) && first_cell >= 0 && cell_count >= 0);
        let total = size(cell_count);
        assert!(size(first_cell).checked_add(total).is_some_and(|n| n <= product(cols, rows))
            && features.len() >= product(cell_count, 3) && changes.len() >= product(cell_count, 2));
        dispatch(&self.state, total, 1, deadline, |first, stop| {
            lane.seed_span(pixels, width, height, stride, forward, first_cell, cols, rows, nx, ny,
                first as i64, stop as i64, first as i64,
                &mut features[first * 3..stop * 3], &mut changes[first * 2..stop * 2]);
            true
        })
    }
    /// Sample both flanks for up to 128 tracks, retaining per-sample validity separately.
    #[cfg(all(target_arch = "wasm32", not(feature = "wasm-threads")))]
    pub(crate) fn height_flanks(&mut self, lane: &mut DecodeNumericalLane, pixels: BarryGray,
        width: i64, height: i64, stride: i64, left_x: f64, left_y: f64, delta_x: f64,
        delta_y: f64, positions: &[i64], tracks: i64, values: &mut [f64], valid: &mut [i64],
        deadline: f64) -> bool {
        self.numeric();
        validate_image(pixels, width, height, stride);
        assert!((0..=128).contains(&tracks));
        let total = size(tracks);
        assert!(positions.len() >= total && values.len() >= total * 10 && valid.len() >= total * 10);
        dispatch(&self.state, total, 1, deadline, |first, stop| {
            lane.flank_span(pixels, width, height, stride, left_x, left_y, delta_x, delta_y,
                positions, first as i64, stop as i64, first as i64,
                &mut values[first * 10..stop * 10], &mut valid[first * 10..stop * 10]);
            true
        })
    }
    /// Compact candidate guards subject to maximum_error while retaining corresponding amplitudes
    /// and geometry. Returns the surviving count, or the algorithm's deadline sentinel.
    #[cfg(all(target_arch = "wasm32", not(feature = "wasm-threads")))]
    pub fn guard_candidates(&mut self, scores: &mut [f64], amplitudes: &mut [f64],
        positions: &mut [f64], widths: &mut [f64], count: i64, maximum_error: f64,
        deadline: f64) -> i64 {
        self.numeric();
        assert!((0..=36864).contains(&count) && !maximum_error.is_nan(), "invalid guard candidate layout");
        let total = size(count);
        assert!(scores.len() >= total && amplitudes.len() >= total && positions.len() >= total
            && widths.len() >= total, "short guard candidate buffers");
        algorithm::barry_core_dn_guard_candidates(scores, amplitudes, positions, widths,
            count, maximum_error, deadline)
    }
    /// Stably order score indices with caller-provided merge scratch.
    /// NaN scores are rejected; false indicates the original deadline was reached.
    #[cfg(all(target_arch = "wasm32", not(feature = "wasm-threads")))]
    pub fn stable_order(&mut self, scores: &[f64], count: i64, indices: &mut [i64],
        work: &mut [i64], deadline: f64) -> bool {
        self.numeric();
        let n = size(count);
        assert!(scores.len() >= n && indices.len() >= n && work.len() >= n);
        for (i, score) in scores[..n].iter().enumerate() {
            if i % 256 == 0 && perf_counter() >= deadline { return false; }
            assert!(!score.is_nan(), "NaN is not supported by stable_order");
        }
        algorithm::barry_core_dn_order(scores, indices, work, count, deadline)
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
            && preparation.black.len() >= 2048 && preparation.white.len() >= 2048,
            "short evidence preparation storage");
        for mode in 0..5 {
            let mut row = inputs.get(records, mode).borrow_mut();
            assert!(row.threshold.len() >= 2048 && row.runs.len() >= size(run_limit)
                && row.reverse_runs.len() >= size(run_limit) && row.edges.len() > size(run_limit));
            row.complete = false;
            row.count = 0;
            row.first_black = false;
        }
        let n = stop - start;
        if !preparation.prepare(profile, nominal_count, start, n, deadline) { return false; }
        let mut counts = [0; 5];
        let mut blacks = [false; 5];
        if preparation.enabled && !dispatch(&self.state, 5, 1, deadline, |first, _| {
            let mut row = inputs.get(records, first as i64).borrow_mut();
            let algorithm::DecodeRunInput { threshold, runs, reverse_runs, edges, .. } = &mut *row;
            let complete = lane.run_mode_span(profile, start, n, first as i64,
                &preparation.black, &preparation.white, &preparation.prefix,
                preparation.low, preparation.high, preparation.window,
                threshold, runs, reverse_runs, edges, run_limit, deadline);
            counts[first] = lane.encoded_count;
            blacks[first] = lane.encoded_first_black;
            complete
        }) { return false; }
        if perf_counter() >= deadline { return false; }
        for mode in 0..5 {
            let mut row = inputs.get(records, mode as i64).borrow_mut();
            if preparation.enabled {
                row.count = counts[mode];
                row.first_black = blacks[mode];
            }
            row.complete = true;
        }
        true
    }
    /// Admit a 50-leaf pattern wave from five evidence records and snapshot requested formats.
    /// Evidence stays borrowed until end_patterns; no overlapping numerical or matrix wave is allowed.
    pub fn begin_patterns(&mut self, records: &RecordPool, wave: &mut DecodeRunWave,
        inputs: RunInputSlots, retail_subtypes: EanUpcSubtypeSet, itf_options: ItfOptions, deadline: f64) {
        let _unwind = self.unwind_scope();
        self.numeric();
        assert!(inputs.len() == 5, "pattern waves require five evidence records");
        assert!(wave.families.len() == 50 && wave.thresholds.len() == 50
            && wave.reverse_flags.len() == 50 && wave.counts.len() == 50
            && wave.first_blacks.len() == 50 && wave.states.len() == 50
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
            assert!(wave.families[task] == (task / 10) as i64
                && wave.thresholds[task] == (task % 10 / 2) as i64
                && wave.reverse_flags[task] == (task % 2) as i64, "invalid logical pattern task");
            let valid = row.admits_pattern(family, self.pattern_requested, itf_options);
            let first_black = if task % 2 == 1 && row.count % 2 == 0 {
                !row.first_black
            } else { row.first_black };
            self.counts[task] = row.count;
            self.first_blacks[task] = first_black;
            let state = if valid {
                wave.counts[task] = row.count;
                wave.first_blacks[task] = i64::from(first_black);
                QUEUED
            } else {
                wave.results.get(records, task as i64).borrow_mut().complete = true;
                COMPLETE
            };
            self.state.states[task].set(state);
            wave.states[task] = state as i64;
        }
        self.inputs = Some(inputs);
        self.deadline = deadline;
        self.active = true;
        self.state.jobs.set(50);
        self.state.phase.set(Phase::Patterns);
    }
    /// Copy terminal states for one family into the public wave; report whether all leaves completed.
    fn publish_family(&self, wave: &mut DecodeRunWave, family: usize) -> bool {
        let mut complete = true;
        for id in family * 10..family * 10 + 10 {
            let state = self.state.states[id].get();
            wave.states[id] = state as i64;
            complete &= state == COMPLETE;
        }
        complete
    }
    /// Drive/wait for one of five pattern families and publish completed leaves.
    /// False means the family is incomplete; completed leaves survive deadline expiry.
    pub fn await_patterns(&mut self, records: &RecordPool, caller: &mut DecodePatternLane,
        wave: &mut DecodeRunWave, family: i64) -> bool {
        let _unwind = self.unwind_scope();
        self.require_open();
        assert!(self.active, "inactive pattern wave");
        assert!((0..=4).contains(&family), "unknown pattern family");
        let family = size(family);
        for id in family * 10..family * 10 + 10 {
            // Native claim expires every pending family before looking for a job.
            if perf_counter() >= self.deadline { self.state.expire(); break; }
            if self.state.states[id].get() != QUEUED { continue; }
            self.state.states[id].set(RUNNING);
            let _active = self.state.metrics.enter();
            let outcome = catch_unwind(AssertUnwindSafe(|| {
                let row = self.inputs.expect("missing pattern inputs")
                    .get(records, (id % 10 / 2) as i64).borrow();
                let runs = if id % 2 == 0 { &row.runs } else { &row.reverse_runs };
                let mut result = wave.results.get(records, id as i64).borrow_mut();
                caller.execute(runs, self.counts[id], self.first_blacks[id], (id / 10) as i64,
                    self.pattern_requested, self.pattern_subtypes, self.pattern_itf, self.deadline, &mut result);
                validate_pattern(&result);
                result.complete
            }));
            match outcome {
                Ok(complete) => self.state.states[id].set(if complete { COMPLETE } else { DEADLINE }),
                Err(failure) => {
                    self.state.states[id].set(CANCELLED);
                    self.state.failure(&*failure);
                    self.state.require_healthy();
                }
            }
        }
        if perf_counter() >= self.deadline { self.state.expire(); }
        self.publish_family(wave, family)
    }
    /// Retire the pattern wave and release its evidence borrow.
    /// With cancel_pending, queued leaves are cancelled rather than decoded; completed
    /// results remain publishable. Repeated retirement is harmless when inactive.
    pub fn end_patterns(&mut self, records: &RecordPool, caller: &mut DecodePatternLane,
        wave: &mut DecodeRunWave, cancel_pending: bool) {
        let _unwind = self.unwind_scope();
        self.require_open();
        if !self.active { return; }
        if !cancel_pending {
            for family in 0..5 { self.await_patterns(records, caller, wave, family); }
        }
        self.state.drain();
        self.inputs = None;
        self.active = false;
        self.state.require_healthy();
        for family in 0..5 { self.publish_family(wave, family); }
    }
    /// Admit up to 128 matrix jobs using the frame dimensions and original deadline.
    /// Snapshots region/known-source metadata; pixels remain borrowed until wave retirement.
    pub fn begin_matrix(&mut self, records: &RecordPool, wave: &mut MatrixJobWave,
        pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64) {
        let _unwind = self.unwind_scope();
        self.numeric();
        assert!((0..=128).contains(&wave.count) && wave.regions.len() == 128
            && wave.results.len() == 128 && wave.states.len() == 128
            && wave.families.len() == 128 && wave.admit_until.len() == 128, "invalid matrix wave layout");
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
            let mut corners = [0.; 8];
            corners.copy_from_slice(&region.corners);
            assert!(corners.iter().all(|x| x.is_finite()), "nonfinite matrix descriptor");
            self.matrix_inputs[id] = MatrixInput { corners, family: wave.families[id],
                rows: region.matrix_rows, columns: region.matrix_columns, size: region.matrix_size,
                qr_subtypes: region.qr_subtypes,
                origin: region.matrix_origin, polarity: region.matrix_polarity,
                threshold: region.matrix_threshold, contrast: region.matrix_contrast,
                error: region.matrix_error, admit_until: wave.admit_until[id] };
        }
        for id in 0..count {
            let mut result = wave.results.get(records, id as i64).borrow_mut();
            result.reset();
            let enabled = self.matrix_requested.has_qr() || self.matrix_requested.has_datamatrix();
            result.complete = !enabled;
            let state = if enabled { QUEUED } else { COMPLETE };
            wave.states[id] = state as i64;
            self.state.states[id].set(state);
        }
        self.deadline = deadline;
        self.dimensions = (width, height, stride);
        self.matrix_count = count;
        self.matrix_active = true;
        self.state.jobs.set(count);
        self.state.phase.set(Phase::Matrix);
    }
    /// Publish one matrix job state and report whether it is complete.
    fn publish_matrix(&self, wave: &mut MatrixJobWave, id: usize) -> bool {
        let state = self.state.states[id].get();
        wave.states[id] = state as i64;
        state == COMPLETE
    }
    /// Drive/wait for a matrix job and publish only its completed result.
    /// The index must address the active wave. Expiry cancels unclaimed work without
    /// turning a partially written frontend into an accepted result.
    pub fn await_matrix(&mut self, records: &RecordPool, caller: &mut QRFrontend,
        dm: &mut DataMatrixFrontend, wave: &mut MatrixJobWave, image: MatrixImage<'_>, index: i64) -> bool {
        let _unwind = self.unwind_scope();
        self.require_open();
        assert!(self.matrix_active, "inactive matrix wave");
        assert!(index >= 0 && index < wave.count, "invalid matrix job index");
        let index = size(index);
        assert!(index < self.matrix_count, "invalid matrix job index");
        if self.state.states[index].get() == QUEUED {
            if perf_counter() >= self.deadline {
                self.state.states[index].set(DEADLINE);
            } else {
                validate_image(image.pixels, image.width, image.height, image.stride);
                assert!(self.dimensions == (image.width, image.height, image.stride),
                    "matrix image dimensions changed during decoding wave");
                let _active = self.state.metrics.enter();
                self.state.states[index].set(RUNNING);
                let input = self.matrix_inputs[index];
                input.region(&mut self.matrix_region);
                let outcome = catch_unwind(AssertUnwindSafe(|| {
                    let known = KnownSources(&mut *caller);
                    known.0.set_subtypes(self.matrix_qr_subtypes);
                    known.0.prepare_known_sources(records, &wave.known_corners,
                        &wave.known_identities[..], &wave.known_warps, wave.known_count);
                    let mut result = wave.results.get(records, index as i64).borrow_mut();
                    result.execute(records, &mut *known.0, dm, &self.matrix_region, image.pixels,
                        image.width, image.height, image.stride, input.family, self.deadline,
                        input.admit_until, self.matrix_requested);
                    validate_matrix(&result);
                    let complete = result.complete && perf_counter() < self.deadline;
                    if !complete { result.reset(); }
                    complete
                }));
                match outcome {
                    Ok(complete) => self.state.states[index].set(if complete { COMPLETE } else { DEADLINE }),
                    Err(failure) => {
                        self.state.states[index].set(CANCELLED);
                        self.state.failure(&*failure);
                        caller.clear_known_sources();
                        self.state.require_healthy();
                    }
                }
            }
        }
        self.publish_matrix(wave, index)
    }
    /// Retire all matrix readers before releasing borrowed pixels.
    /// Finishing pending portable jobs requires an image; cancellation needs no image
    /// and does not execute queued recognition. Completed result slots remain in their pools.
    pub fn end_matrix(&mut self, records: &RecordPool, caller: &mut QRFrontend,
        dm: &mut DataMatrixFrontend, wave: &mut MatrixJobWave, image: Option<MatrixImage<'_>>,
        cancel_pending: bool) {
        let _unwind = self.unwind_scope();
        if !self.matrix_active { return; }
        let outcome = catch_unwind(AssertUnwindSafe(|| {
            if !cancel_pending {
                let image = image.expect("matrix image required to finish pending decoding jobs");
                for id in 0..self.matrix_count {
                    self.await_matrix(records, caller, dm, wave, image, id as i64);
                }
            }
        }));
        self.state.drain();
        self.matrix_active = false;
        caller.clear_known_sources();
        if let Err(failure) = outcome { std::panic::resume_unwind(failure); }
        self.state.require_healthy();
        for id in 0..self.matrix_count { self.publish_matrix(wave, id); }
    }
    /// Retire pending execution and mark this object closed; subsequent recognition is invalid.
    /// Retained outputs are separate from borrowed input lifetimes.
    pub fn close(&mut self) {
        self.state.drain();
        self.inputs = None;
        self.active = false;
        self.matrix_active = false;
        self.closed = true;
    }
}
impl Drop for ExecutionClient { fn drop(&mut self) { self.close(); } }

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
        6 => (1..=64).contains(&bytes.len())
            && bytes.iter().all(|&c| b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-. $/+%".contains(&c)),
        7 => (1..=120).contains(&bytes.len()) && bytes.is_ascii(),
        8 | 9 => {
            let digits = (2..=128).contains(&bytes.len()) && bytes.len() % 2 == 0
                && bytes.iter().all(u8::is_ascii_digit);
            digits && (kind == 8 || (bytes.len() == 14 && bytes.iter().enumerate()
                .map(|(i, &digit)| (digit - b'0') as usize * if i % 2 == 0 { 3 } else { 1 })
                .sum::<usize>() % 10 == 0))
        }
        10 => (1..=81).contains(&bytes.len()) && bytes.iter().all(u8::is_ascii_digit),
        _ => true,
    };
    assert!(valid, "invalid linear pattern text");
}
/// Validate finite accepted matrix geometry, payload bounds and family-specific warp state.
fn validate_matrix(result: &MatrixJobResult) {
    if !result.accepted { return; }
    assert!(result.text.len() <= 8192 && result.fit_error.is_finite() && result.fit_error >= 0.,
        "invalid matrix result");
    assert!(result.corners[..8].iter().all(|x| x.is_finite()), "nonfinite matrix result corners");
    if result.family == 0 {
        assert!(result.qr_warp[..98].iter().all(|x| x.is_finite()), "nonfinite matrix result warp");
    } else {
        assert!(result.family == 1 && (0..=4096).contains(&result.dm_payload_length), "invalid DM matrix result");
    }
}

// Cleanup never reborrows the record whose validation or leaf may have panicked.
/// Borrow-scope guard that retires work and poisons execution during unwinding.
pub(crate) struct PatternUnwind(Rc<ExecutionState>);
impl Drop for PatternUnwind {
    /// Retire the scope/resource on every exit, including unwind, before borrowed state can escape.
    fn drop(&mut self) {
        if std::thread::panicking() {
            self.0.drain();
            self.0.poison("owner decoding borrow scope unwound".into());
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Construct a deterministic affine-intensity image for exact interpolation expectations.
    fn affine_pixels() -> [u8; 63] {
        let mut pixels = [239; 63];
        for y in 0..6 {
            for x in 0..8 { pixels[y * 11 + x] = (17 * x + 11 * y) as u8; }
        }
        pixels
    }

    // Independent, checksum-valid EAN-13 4006381333931, including quiet zones.
    /// Populate independent EAN run evidence for lazy-wave/cancellation tests.
    fn ean_evidence(records: &mut RecordPool) -> RunInputSlots {
        const L: [&str; 10] = ["0001101", "0011001", "0010011", "0111101", "0100011",
            "0110001", "0101111", "0111011", "0110111", "0001011"];
        const G: [&str; 10] = ["0100111", "0110011", "0011011", "0100001", "0011101",
            "0111001", "0000101", "0010001", "0001001", "0010111"];
        let mut bits = String::from("00000000000101");
        for (digit, odd) in [(0, true), (0, false), (6, true), (3, true), (8, false), (1, false)] {
            bits.push_str(if odd { L[digit] } else { G[digit] });
        }
        bits.push_str("01010");
        for digit in [3, 3, 3, 9, 3, 1] {
            for bit in L[digit].bytes() { bits.push(if bit == b'0' { '1' } else { '0' }); }
        }
        bits.push_str("10100000000000");
        let mut runs: Vec<f64> = Vec::new();
        let mut previous = b' ';
        for bit in bits.bytes() {
            if bit == previous {
                *runs.last_mut().unwrap() += 1.;
            } else {
                runs.push(1.);
                previous = bit;
            }
        }
        let inputs = algorithm::decode_run_inputs(records);
        for mode in 0..5 {
            let mut input = inputs.get(records, mode).borrow_mut();
            input.runs[..runs.len()].copy_from_slice(&runs);
            for (i, value) in runs.iter().rev().enumerate() { input.reverse_runs[i] = *value; }
            input.count = runs.len() as i64;
            input.first_black = false;
            input.complete = true;
        }
        inputs
    }

    /// Regression contract: serial sample tiles preserve coordinates padding and expired reuse.
    #[test]
    fn serial_sample_tiles_preserve_coordinates_padding_and_expired_reuse() {
        let pixels = affine_pixels();
        let gray = BarryGray::new(&pixels);
        let owner = ExecutionOwner::new(1);
        let mut client = owner.client();
        let mut lane = DecodeNumericalLane::new();
        let origins = [0., 0., 0.75, 1.75, 5., 3.75];
        let deltas = [0.003, 0.0001, -0.001, 0.0002, 0.002, -0.0001];
        for columns in [1_i64, 63, 65, 257, 1023, 2048] {
            let total = 3 * columns as usize;
            let mut values = vec![-99.; total + 3];
            let mut valid = vec![-8; total + 3];
            assert!(!client.sample_rows(&mut lane, gray, 8, 6, 11, &origins, &deltas,
                3, columns, &mut values, &mut valid, f64::NEG_INFINITY));
            assert!(values.iter().all(|&x| x == -99.));
            assert!(valid.iter().all(|&x| x == -8));
            owner.with_call(|| {
                assert!(client.sample_rows(&mut lane, gray, 8, 6, 11, &origins, &deltas,
                    3, columns, &mut values, &mut valid, f64::INFINITY));
            });
            assert_eq!(values[0], 0.);
            assert_eq!(values[columns as usize], 32.);
            assert_eq!(values[2 * columns as usize], 126.25);
            for row in 0..3 {
                for column in 0..columns as usize {
                    let x = origins[row * 2] + column as f64 * deltas[row * 2];
                    let y = origins[row * 2 + 1] + column as f64 * deltas[row * 2 + 1];
                    let index = row * columns as usize + column;
                    if x < 0. || y < 0. || x > 7. || y > 5. {
                        assert_eq!(valid[index], 0);
                    } else {
                        assert_eq!(valid[index], 1);
                        assert!((values[index] - (17. * x + 11. * y)).abs() < 1e-12);
                    }
                }
            }
            assert_eq!(&values[total..], &[-99.; 3]);
            assert_eq!(&valid[total..], &[-8; 3]);
        }
    }

    /// Regression contract: serial moments fold all tiles without touching output on expiry.
    #[test]
    fn serial_moments_fold_all_tiles_without_touching_output_on_expiry() {
        let owner = ExecutionOwner::new(1);
        let mut client = owner.client();
        let mut lane = DecodeNumericalLane::new();
        let pixels = affine_pixels();
        let gray = BarryGray::new(&pixels);
        let quad = [1., 1., 6., 1., 6., 4., 1., 4.];
        let mut moments = [-9.; 4];
        assert!(!client.source_moments(&mut lane, gray, 8, 6, 11, &quad, 128, 256,
            false, &mut moments, f64::NEG_INFINITY));
        assert_eq!(moments, [-9.; 4]);
        for observed_only in [false, true] {
            assert!(client.source_moments(&mut lane, gray, 8, 6, 11, &quad, 128, 256,
                observed_only, &mut moments, f64::INFINITY));
            assert_eq!(moments, [1156. * 32768., 748. * 32768., 484. * 32768., -9.]);
        }
    }

    /// Regression contract: serial patterns are lazy cancel without borrowing and keep finished family.
    #[test]
    fn serial_patterns_are_lazy_cancel_without_borrowing_and_keep_finished_family() {
        let owner = ExecutionOwner::new(1);
        let mut client = owner.client();
        let mut records = RecordPool::new();
        let inputs = ean_evidence(&mut records);
        let mut wave = DecodeRunWave::new(&mut records);
        let mut lane = DecodePatternLane::new();
        client.begin_patterns(&records, &mut wave, inputs, EanUpcSubtypeSet::ALL, ItfOptions::default(), f64::INFINITY);
        assert!(wave.states.iter().all(|&state| state == QUEUED as i64));
        assert!(!wave.results.get(&records, 0).borrow().complete);
        assert!(client.await_patterns(&records, &mut lane, &mut wave, 0));
        assert_eq!(wave.results.get(&records, 0).borrow().text, "4006381333931");
        assert!(wave.results.get(&records, 0).borrow().accepted);
        // If end ran any remaining descriptor, this live input borrow would fail.
        let blocked = inputs.get(&records, 4).borrow_mut();
        client.end_patterns(&records, &mut lane, &mut wave, true);
        drop(blocked);
        assert!(wave.states[..10].iter().all(|&state| state == COMPLETE as i64));
        assert!(wave.states[10..].iter().all(|&state| state == CANCELLED as i64));
        assert_eq!(wave.results.get(&records, 0).borrow().text, "4006381333931");
        client.begin_patterns(&records, &mut wave, inputs, EanUpcSubtypeSet::ALL, ItfOptions::default(), f64::INFINITY);
        client.end_patterns(&records, &mut lane, &mut wave, false);
        assert!(wave.states.iter().all(|&state| state == COMPLETE as i64));
        assert_eq!(wave.results.get(&records, 0).borrow().symbology, "EAN_13");
    }

    /// Regression contract: serial pattern expiry preserves completed prefix and reuses the same inputs.
    #[test]
    fn serial_pattern_expiry_preserves_completed_prefix_and_reuses_the_same_inputs() {
        let owner = ExecutionOwner::new(1);
        let mut client = owner.client();
        let mut records = RecordPool::new();
        let inputs = ean_evidence(&mut records);
        let mut wave = DecodeRunWave::new(&mut records);
        let mut lane = DecodePatternLane::new();
        client.begin_patterns(&records, &mut wave, inputs, EanUpcSubtypeSet::ALL, ItfOptions::default(), f64::INFINITY);
        assert!(client.await_patterns(&records, &mut lane, &mut wave, 0));
        client.deadline = f64::NEG_INFINITY;
        assert!(!client.await_patterns(&records, &mut lane, &mut wave, 1));
        client.end_patterns(&records, &mut lane, &mut wave, true);
        assert!(wave.states[..10].iter().all(|&state| state == COMPLETE as i64));
        assert!(wave.states[10..].iter().all(|&state| state == DEADLINE as i64));
        assert_eq!(wave.results.get(&records, 0).borrow().text, "4006381333931");
        client.begin_patterns(&records, &mut wave, inputs, EanUpcSubtypeSet::ALL, ItfOptions::default(), f64::INFINITY);
        assert!(client.await_patterns(&records, &mut lane, &mut wave, 0));
        client.end_patterns(&records, &mut lane, &mut wave, true);
        assert_eq!(wave.results.get(&records, 0).borrow().text, "4006381333931");
    }

    #[test]
    fn itf_iata_serial_wave_uses_options_and_returns_only_current_span_evidence() {
        use crate::options::{ItfSubtype, ItfSubtypeSet, Symbology};
        use super::super::{has_itf_evidence, iata_profile, pattern_run_limit, FAMILY_ITF};
        let owner = ExecutionOwner::new(1);
        let mut client = owner.client();
        let mut records = RecordPool::new();
        let inputs = algorithm::decode_run_inputs(&mut records);
        let mut wave = DecodeRunWave::new(&mut records);
        let mut numerical = DecodeNumericalLane::new();
        let mut preparation = DecodeEvidencePreparation::new();
        let mut pattern = DecodePatternLane::new();
        let requested = SymbologySet::EMPTY.with(Symbology::Itf);
        let iata = ItfSubtypeSet::EMPTY.with(ItfSubtype::Iata2Of5);
        let bounded = ItfOptions::new(iata, None, Some(80)).unwrap();
        let standard = ItfOptions::new(ItfSubtypeSet::EMPTY.with(ItfSubtype::Standard), None, None).unwrap();
        let profile = iata_profile(81);
        let count = profile.len() as i64;
        client.set_symbologies(requested);
        for (options, expected_runs, accepted, rejected) in [
            (bounded, 819, false, true),
            (standard, 802, false, false),
            (ItfOptions::default(), 819, true, false),
        ] {
            owner.with_call(|| {
                let limit = pattern_run_limit(FAMILY_ITF, requested, options);
                assert!(client.run_evidence(&records, &mut numerical, &mut preparation, &profile,
                    count, count, 0, count, inputs, limit, f64::INFINITY));
                assert_eq!(inputs.get(&records, 2).borrow().count, expected_runs);
                client.begin_patterns(&records, &mut wave, inputs, EanUpcSubtypeSet::ALL, options, f64::INFINITY);
                assert!(client.await_patterns(&records, &mut pattern, &mut wave, FAMILY_ITF));
                client.end_patterns(&records, &mut pattern, &mut wave, true);
            });
            let result = wave.results.get(&records, 44).borrow();
            assert!(result.complete);
            assert_eq!(result.accepted, accepted);
            assert_eq!(has_itf_evidence(&result.rejected), rejected);
            if accepted {
                assert_eq!(result.symbology, "IATA_2_OF_5");
                assert_eq!(result.text, "0".repeat(81));
            } else {
                assert!(result.text.is_empty());
            }
        }
    }

    /// Regression contract: serial matrix cancel expiry admission and fatal cleanup are distinct.
    #[test]
    fn serial_matrix_cancel_expiry_admission_and_fatal_cleanup_are_distinct() {
        let owner = ExecutionOwner::new(1);
        let mut client = owner.client();
        let mut records = RecordPool::new();
        let mut wave = MatrixJobWave::new(&mut records);
        let mut qr = QRFrontend::new(&mut records);
        let mut dm = DataMatrixFrontend::new(&mut records);
        let pixels = affine_pixels();
        let image = MatrixImage { pixels: BarryGray::new(&pixels), width: 8, height: 6, stride: 11 };
        wave.reset(&records, 2);
        wave.families[1] = 1;
        wave.known_count = 1;
        wave.known_identities[0] = crate::pipeline::records::QrSourceIdentity {
            version: 1, size: 21, subtype: crate::QrSubtype::Model2 as i64,
        };
        wave.known_corners[..8].copy_from_slice(&[0., 0., 8., 0., 8., 6., 0., 6.]);
        client.begin_matrix(&records, &mut wave, image.pixels, 8, 6, 11, f64::INFINITY);
        let blocked = wave.results.get(&records, 0).borrow_mut();
        client.end_matrix(&records, &mut qr, &mut dm, &mut wave, None, true);
        drop(blocked);
        assert_eq!(&wave.states[..2], &[CANCELLED as i64; 2]);
        assert_eq!(qr.known_count, 0);

        client.begin_matrix(&records, &mut wave, image.pixels, 8, 6, 11, f64::NEG_INFINITY);
        assert!(!client.await_matrix(&records, &mut qr, &mut dm, &mut wave, image, 0));
        client.end_matrix(&records, &mut qr, &mut dm, &mut wave, None, true);
        assert_eq!(&wave.states[..2], &[DEADLINE as i64, CANCELLED as i64]);
        assert!(!wave.results.get(&records, 0).borrow().complete);

        wave.admit_until[..2].fill(f64::NEG_INFINITY);
        client.begin_matrix(&records, &mut wave, image.pixels, 8, 6, 11, f64::INFINITY);
        assert!(client.await_matrix(&records, &mut qr, &mut dm, &mut wave, image, 0));
        assert_eq!(qr.known_count, 0);
        assert_eq!(wave.results.get(&records, 0).borrow().stop_code, 3);
        client.end_matrix(&records, &mut qr, &mut dm, &mut wave, None, true);
        assert_eq!(&wave.states[..2], &[COMPLETE as i64, CANCELLED as i64]);
        assert!(wave.results.get(&records, 0).borrow().complete);

        // Non-canceling end borrows the image transiently and finishes both jobs.
        client.begin_matrix(&records, &mut wave, image.pixels, 8, 6, 11, f64::INFINITY);
        client.end_matrix(&records, &mut qr, &mut dm, &mut wave, Some(image), false);
        assert_eq!(&wave.states[..2], &[COMPLETE as i64; 2]);
        assert_eq!(qr.known_count, 0);
        qr.close();
        client.begin_matrix(&records, &mut wave, image.pixels, 8, 6, 11, f64::INFINITY);
        assert!(catch_unwind(AssertUnwindSafe(|| {
            client.await_matrix(&records, &mut qr, &mut dm, &mut wave, image, 0);
        })).is_err());
        assert!(client.matrix_failed());
        assert_eq!(qr.known_count, 0);
        assert_eq!(client.state.phase.get(), Phase::Idle);
        assert_eq!(client.state.states[1].get(), CANCELLED);
        assert!(catch_unwind(AssertUnwindSafe(|| client.require_local_numerics())).is_err());
        client.close();
        client.close();
    }

    /// Regression contract: serial call unwind cancels pending work and permanently poisons owner.
    #[test]
    fn serial_call_unwind_cancels_pending_work_and_permanently_poisons_owner() {
        let mut owner = ExecutionOwner::new(1);
        let mut client = owner.client();
        let mut records = RecordPool::new();
        let inputs = ean_evidence(&mut records);
        let mut wave = DecodeRunWave::new(&mut records);
        assert!(catch_unwind(AssertUnwindSafe(|| owner.with_call(|| {
            client.begin_patterns(&records, &mut wave, inputs, EanUpcSubtypeSet::ALL, ItfOptions::default(), f64::INFINITY);
            panic!("intentional owner failure");
        }))).is_err());
        assert!(client.matrix_failed());
        assert!(client.state.states[..50].iter().all(|state| state.get() == CANCELLED));
        assert!(catch_unwind(AssertUnwindSafe(|| owner.with_call(|| ()))).is_err());
        client.close();
        owner.close();
        owner.close();
        assert!(catch_unwind(AssertUnwindSafe(|| owner.with_call(|| ()))).is_err());

        let mut clean_owner = ExecutionOwner::new(1);
        let mut clean_client = clean_owner.client();
        clean_client.close();
        assert!(catch_unwind(AssertUnwindSafe(|| clean_client.require_local_numerics())).is_err());
        clean_owner.close();
        assert!(catch_unwind(AssertUnwindSafe(|| clean_owner.with_call(|| ()))).is_err());
    }

    /// Regression contract: serial selection skips disabled inputs and preserves requested ean.
    #[test]
    fn serial_selection_skips_disabled_inputs_and_preserves_requested_ean() {
        let owner = ExecutionOwner::new(1);
        let mut client = owner.client();
        let mut records = RecordPool::new();
        let inputs = ean_evidence(&mut records);
        let mut wave = DecodeRunWave::new(&mut records);
        let mut lane = DecodePatternLane::new();
        let requested = SymbologySet::EMPTY.with(crate::options::Symbology::EanUpc);
        client.set_symbologies(requested);
        client.begin_patterns(&records, &mut wave, inputs, EanUpcSubtypeSet::ALL, ItfOptions::default(), f64::INFINITY);
        assert!(wave.states[..10].iter().all(|&state| state == QUEUED as i64));
        assert!(wave.states[10..].iter().all(|&state| state == COMPLETE as i64));
        assert!(client.await_patterns(&records, &mut lane, &mut wave, 0));
        assert_eq!(wave.results.get(&records, 0).borrow().text, "4006381333931");
        client.end_patterns(&records, &mut lane, &mut wave, false);
        client.set_symbologies(SymbologySet::EMPTY);
        let blocked = inputs.get(&records, 0).borrow_mut();
        client.begin_patterns(&records, &mut wave, inputs, EanUpcSubtypeSet::ALL, ItfOptions::default(), f64::NEG_INFINITY);
        assert!(wave.states.iter().all(|&state| state == COMPLETE as i64));
        client.end_patterns(&records, &mut lane, &mut wave, false);
        drop(blocked);
        assert!(wave.results.get(&records, 0).borrow().text.is_empty());
    }

    /// Regression contract: serial frame metrics reset and supplied localization are authoritative.
    #[test]
    fn serial_frame_metrics_reset_and_supplied_localization_are_authoritative() {
        assert_eq!(ExecutionOwner::available_participants(), 1);
        assert!(catch_unwind(|| ExecutionOwner::new(2)).is_err());
        let owner = ExecutionOwner::new(1);
        let pixels = affine_pixels();
        let image = MatrixImage { pixels: BarryGray::new(&pixels), width: 8, height: 6, stride: 11 };
        owner.reset_call_metrics();
        assert_eq!(owner.execution_info(), ExecutionInfo { available_cpus: super::super::source::observed_available_cpus().unwrap(), participant_limit: 1,
            pool_helpers: 0, participants_used: 0, peak_participants: 0 });
        owner.with_frame(image, f64::INFINITY, SymbologySet::ALL, FrameMode::Scan, || {
            let frame = owner.frame_client();
            let _localization = frame.localization_scope();
            let _nested = frame.localization_scope();
        });
        assert_eq!(owner.execution_info().participants_used, 1);
        assert_eq!(owner.execution_info().peak_participants, 1);
        assert!(owner.localization_ms().unwrap() >= 0.);
        owner.reset_call_metrics();
        assert_eq!(owner.execution_info().participants_used, 0);
        owner.with_frame(image, f64::INFINITY, SymbologySet::ALL,
            FrameMode::DecodeRegions, || ());
        assert_eq!(owner.localization_ms(), Some(0.));
        owner.reset_call_metrics();
        owner.with_frame(image, f64::NEG_INFINITY, SymbologySet::ALL,
            FrameMode::Scan, || ());
        assert_eq!(owner.execution_info().participants_used, 0);
        owner.reset_call_metrics();
        owner.with_frame(image, f64::INFINITY, SymbologySet::EMPTY, FrameMode::Scan, || ());
        assert_eq!(owner.execution_info().participants_used, 0);
    }
}
