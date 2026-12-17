// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Portable frame-task admission, caller driving and participation metrics.
//! Shared queues retain actor handles but only borrow pixels within a frame root.
//! Readers are counted before execution and drained before root retirement.
//! Localization scopes measure the union of active wall-time intervals; nested
//! scopes do not multiply elapsed time, and scope guards remain thread-confined.

//! Call-scoped portable source authority, separate from numerical wave drains.
use super::super::source::{FramePriority, FrameTaskHandle};
use super::super::MatrixImage;
use crate::algorithm::BarryGray;
use crate::clock::perf_counter;
use crate::options::{FrameMode, SymbologySet};
use std::collections::VecDeque;
use std::sync::{Arc, Condvar, Mutex};
use std::sync::atomic::{AtomicU8, AtomicUsize, Ordering};

const QUEUE_CAPACITY: usize = 128;
#[derive(Clone, Copy)]
struct Root { pixels: usize, length: usize, width: i64, height: i64, stride: i64,
    deadline: f64, requested: SymbologySet, sources: bool }
struct Queue { root: Option<Root>, ready: VecDeque<FrameTaskHandle>,
    sources: VecDeque<(FramePriority, FrameTaskHandle)>,
    readers: usize, stopping: bool, failed: bool,
    #[cfg(all(target_arch = "wasm32", feature = "wasm-threads"))]
    dispatching: bool,
}
impl Queue {
    /// Helpers bypass structural sources without changing the order of the remaining work.
    fn next_geometry(&self) -> Option<usize> {
        self.sources.iter().position(|(priority, _)| *priority == FramePriority::Source)
    }
    /// Ready decodes preempt source exploration on the owner only.
    fn claim(&mut self, owner: bool, ready_only: bool) -> Option<FrameTaskHandle> {
        if owner && !self.ready.is_empty() { return self.ready.pop_front(); }
        if ready_only { return None; }
        let index = if owner { 0 } else { self.next_geometry()? };
        self.sources.remove(index).map(|(_, task)| task)
    }
}
#[derive(Default)]
struct Union { active: usize, opened: f64, elapsed: f64 }
/// Shared observed participant-use flags and simultaneous activity counters.
pub(super) struct CallMetrics {
    /// Per-participant observed-use flags for this call.
    pub(super) used: Box<[AtomicU8]>,
    active: AtomicUsize,
    depths: Box<[AtomicUsize]>,
    /// Peak simultaneous participant count observed in this call.
    pub(super) peak: AtomicUsize,
    index: fn() -> usize,
}
impl CallMetrics {
    /// Allocate per-lane use flags with the supplied lane-index callback and zero activity counters.
    pub(super) fn new(capacity: usize, index: fn() -> usize) -> Self {
        Self { used: (0..capacity).map(|_| AtomicU8::new(0)).collect(),
            depths: (0..capacity).map(|_| AtomicUsize::new(0)).collect(),
            active: AtomicUsize::new(0), peak: AtomicUsize::new(0), index }
    }
    /// The dedicated caller is participant zero; every Rayon worker has a positive index.
    fn is_owner(&self) -> bool { (self.index)() == 0 }
    /// Record participation/localization entry and retain the matching retirement obligation.
    pub(super) fn enter(&self) -> Participation<'_> {
        self.start();
        Participation(self)
    }
    /// Mark this lane used; only its outermost nested entry increments simultaneous participation.
    fn start(&self) {
        let id = (self.index)();
        self.used[id].store(1, Ordering::Release);
        if self.depths[id].fetch_add(1, Ordering::AcqRel) == 0 {
            let active = self.active.fetch_add(1, Ordering::AcqRel) + 1;
            self.peak.fetch_max(active, Ordering::AcqRel);
        }
    }
    /// Close the active scope and retire its associated participation accounting.
    fn end(&self) {
        if self.depths[(self.index)()].fetch_sub(1, Ordering::AcqRel) == 1 {
            self.active.fetch_sub(1, Ordering::AcqRel);
        }
    }
    /// Clear observed-use and peak counters only when no participation guards remain.
    pub(super) fn reset(&self) {
        assert_eq!(self.active.load(Ordering::Acquire), 0, "active execution metric reset");
        for used in &self.used { used.store(0, Ordering::Release); }
        self.peak.store(0, Ordering::Release);
    }
}
/// RAII participation counter guard for one dynamically active lane.
pub(super) struct Participation<'a>(&'a CallMetrics);
impl Drop for Participation<'_> {
    /// Retire the scope/resource on every exit, including unwind, before borrowed state can escape.
    fn drop(&mut self) { self.0.end(); }
}
struct Shared { queue: Mutex<Queue>, wake: Condvar, union: Mutex<Union>,
    metrics: Arc<CallMetrics>,
    #[cfg(all(target_arch = "wasm32", feature = "wasm-threads"))]
    helpers: usize,
}
/// Cloneable frame admission handle; queued tasks do not own the current image.
#[derive(Clone)]
pub struct FrameClient { shared: Arc<Shared> }
impl std::fmt::Debug for FrameClient {
    /// Expose lifecycle metadata for debugging without copying numerical banks or borrowed pixels.
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        let q = self.shared.queue.lock().unwrap();
        f.debug_struct("FrameClient").field("rooted", &q.root.is_some())
            .field("queued", &(q.ready.len() + q.sources.len())).field("readers", &q.readers).finish()
    }
}
impl FrameClient {
    /// Create shared frame scheduling state with retained metrics and the configured helper capacity.
    pub(super) fn new(
        metrics: Arc<CallMetrics>,
        #[cfg(all(target_arch = "wasm32", feature = "wasm-threads"))] helpers: usize,
    ) -> Self {
        Self { shared: Arc::new(Shared { queue: Mutex::new(Queue { root: None,
            ready: VecDeque::with_capacity(QUEUE_CAPACITY), sources: VecDeque::with_capacity(QUEUE_CAPACITY),
            readers: 0, stopping: false, failed: false,
            #[cfg(all(target_arch = "wasm32", feature = "wasm-threads"))]
            dispatching: false,
        }), wake: Condvar::new(), union: Mutex::new(Union::default()), metrics,
            #[cfg(all(target_arch = "wasm32", feature = "wasm-threads"))]
            helpers,
        }) }
    }
    /// Reset active metadata/results for reuse while retaining allocated scratch capacity.
    pub(super) fn reset(&self) {
        let q = self.shared.queue.lock().unwrap();
        assert!(q.root.is_none() && q.readers == 0, "active frame reset");
        *self.shared.union.lock().unwrap() = Union::default();
    }
    /// Install one dynamically borrowed frame root and its deadline/admission policy.
    pub(super) fn begin(&self, image: MatrixImage<'_>, deadline: f64,
        requested: SymbologySet, mode: FrameMode) {
        let mut q = self.shared.queue.lock().unwrap();
        assert!(q.root.is_none() && q.readers == 0, "reentrant frame root");
        assert!(!q.failed, "fatal source execution error");
        q.stopping = false;
        q.root = Some(Root { pixels: image.pixels.as_slice().as_ptr() as usize,
            length: image.pixels.as_slice().len(), width: image.width, height: image.height,
            stride: image.stride, deadline, requested, sources: mode != FrameMode::DecodeRegions });
    }
    /// Try to enqueue a retained frame actor at the requested priority.
    /// False indicates admission failed; successful admission does not transfer pixel ownership.
    pub fn submit(&self, task: FrameTaskHandle, priority: FramePriority) -> bool {
        let mut q = self.shared.queue.lock().unwrap();
        let Some(root) = q.root else { return false; };
        if q.stopping || q.failed || root.requested.is_empty() || perf_counter() >= root.deadline
            || (!root.sources && priority != FramePriority::ReadyDecode)
            || q.ready.len() + q.sources.len() == QUEUE_CAPACITY { return false; }
        match priority {
            FramePriority::ReadyDecode => q.ready.push_back(task),
            FramePriority::OwnerSource | FramePriority::Source => q.sources.push_back((priority, task)),
        }
        self.shared.wake.notify_all();
        #[cfg(all(target_arch = "wasm32", feature = "wasm-threads"))]
        if priority == FramePriority::Source && self.shared.helpers != 0 && !q.dispatching {
            self.kick(q);
        }
        true
    }
    /// Execute available frame work on the calling participant; return whether work ran.
    pub fn drive(&self) -> bool {
        self.drive_selected(false)
    }
    /// Execute one already-admitted decoder on the owner without stealing source work.
    pub fn drive_ready(&self) -> bool {
        self.drive_selected(true)
    }
    /// Drive one caller-side task at the selected priority while retaining root-reader accounting.
    fn drive_selected(&self, ready_only: bool) -> bool {
        let (task, root) = {
            let mut q = self.shared.queue.lock().unwrap();
            let Some(root) = q.root else { return false; };
            if q.failed || perf_counter() >= root.deadline {
                q.ready.clear(); q.sources.clear(); return false;
            }
            let Some(task) = q.claim(self.shared.metrics.is_owner(), ready_only) else { return false; };
            q.readers += 1;
            (task, root)
        };
        struct Reader<'a>(&'a Shared);
        impl Drop for Reader<'_> {
            /// Retire the scope/resource on every exit, including unwind, before borrowed state can escape.
            fn drop(&mut self) {
                let mut q = self.0.queue.lock().unwrap();
                q.readers -= 1;
                if std::thread::panicking() { q.failed = true; q.ready.clear(); q.sources.clear(); }
                self.0.wake.notify_all();
            }
        }
        let _reader = Reader(&self.shared);
        let _active = self.shared.metrics.enter();
        // The frame root is immutable and remains installed until all readers
        // join. Only this narrow span is registered; no workspace or records.
        let pixels = unsafe { std::slice::from_raw_parts(root.pixels as *const u8, root.length) };
        task.lock().unwrap().run(MatrixImage { pixels: BarryGray::new(pixels), width: root.width,
            height: root.height, stride: root.stride }, root.deadline, root.requested);
        true
    }
    /// Retire outstanding claims before any borrowed input or output can be released.
    pub fn drain(&self) {
        assert!(self.shared.metrics.is_owner(), "only the owner can drain frame work");
        loop {
            while self.drive() {}
            let q = self.shared.queue.lock().unwrap();
            // A reader may have submitted owner-only work between drive and this lock.
            if !q.ready.is_empty() || !q.sources.is_empty() { continue; }
            if q.readers == 0 {
                let failed = q.failed;
                drop(q);
                assert!(!failed, "fatal source execution error");
                return;
            }
            drop(self.shared.wake.wait(q).unwrap());
        }
    }
    /// Retire the frame root, optionally cancelling unclaimed actors, after all readers drain.
    pub(super) fn finish(&self, cancel: bool) {
        let result = if cancel { Ok(()) } else {
            std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| self.drain()))
        };
        let mut q = self.shared.queue.lock().unwrap();
        q.stopping = true;
        q.ready.clear(); q.sources.clear();
        self.shared.wake.notify_all();
        while q.readers > 0 { q = self.shared.wake.wait(q).unwrap(); }
        q.root = None;
        drop(q);
        if let Err(failure) = result { std::panic::resume_unwind(failure); }
    }
    /// Reserve a single dispatcher while the queue lock still protects the eligible source.
    #[cfg(all(target_arch = "wasm32", feature = "wasm-threads"))]
    fn kick(&self, mut q: std::sync::MutexGuard<'_, Queue>) {
        struct Dispatch(FrameClient);
        impl Drop for Dispatch {
            /// Re-arm only for remaining geometry, without a gap in the reader lease.
            fn drop(&mut self) {
                let mut q = self.0.shared.queue.lock().unwrap();
                q.dispatching = false;
                q.readers -= 1;
                if std::thread::panicking() {
                    q.failed = true; q.ready.clear(); q.sources.clear();
                }
                self.0.shared.wake.notify_all();
                if q.next_geometry().is_some() { self.0.kick(q); }
            }
        }
        q.dispatching = true;
        // Retirement must also wait for helpers that have not yet started their callback.
        q.readers += 1;
        drop(q);
        let dispatch = Dispatch(self.clone());
        rayon::spawn_fifo(move || {
            let frame = &dispatch.0;
            let outcome = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                rayon::broadcast(|context| {
                    if context.index() < frame.shared.helpers { frame.drive(); }
                });
            }));
            if outcome.is_err() {
                let mut q = frame.shared.queue.lock().unwrap();
                q.failed = true; q.ready.clear(); q.sources.clear();
            }
        });
    }
    /// Start a thread-confined localization timing scope; Drop closes the interval.
    /// Overlapping scopes contribute their time union rather than summed CPU durations.
    pub fn localization_scope(&self) -> LocalizationScope {
        let mut union = self.shared.union.lock().unwrap();
        if union.active == 0 { union.opened = perf_counter(); }
        union.active += 1;
        self.shared.metrics.start();
        LocalizationScope(self.shared.clone(), std::marker::PhantomData)
    }
    /// Return observed localization wall time in milliseconds when available.
    pub(super) fn localization_ms(&self) -> f64 {
        let union = self.shared.union.lock().unwrap();
        1000. * (union.elapsed + if union.active == 0 { 0. } else { perf_counter() - union.opened })
    }
}
/// Thread-confined RAII guard for union-of-interval localization timing.
pub struct LocalizationScope(Arc<Shared>, std::marker::PhantomData<std::rc::Rc<()>>);
impl Drop for LocalizationScope {
    /// Retire the scope/resource on every exit, including unwind, before borrowed state can escape.
    fn drop(&mut self) {
        let mut union = self.0.union.lock().unwrap();
        union.active -= 1;
        if union.active == 0 { union.elapsed += perf_counter() - union.opened; }
        self.0.metrics.end();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use super::super::super::source::FrameTask;
    use std::cell::Cell;
    use std::sync::Barrier;
    thread_local! { static SLOT: Cell<usize> = const { Cell::new(0) }; }
    /// Address one bounded publication/result slot after validating its element index.
    fn slot() -> usize { SLOT.with(Cell::get) }

    struct ReadPixels { output: Arc<Mutex<Vec<(u8, u32)>>>, offset: usize }
    impl FrameTask for ReadPixels {
        /// Execute the actor/job exclusively for this invocation; the supplied frame borrow must not be retained.
        fn run(&mut self, image: MatrixImage<'_>, deadline: f64, requested: SymbologySet) {
            assert!(perf_counter() < deadline);
            self.output.lock().unwrap().push((image.pixels.as_slice()[self.offset], requested.bits()));
        }
    }
    /// Create a test actor that observes the supplied frame without retaining its pixel borrow.
    fn read_task(output: &Arc<Mutex<Vec<(u8, u32)>>>, offset: usize) -> FrameTaskHandle {
        Arc::new(Mutex::new(ReadPixels { output: Arc::clone(output), offset }))
    }

    /// Regression contract: frame priority capacity masks and image retirement are real.
    #[test]
    fn frame_priority_capacity_masks_and_image_retirement_are_real() {
        let metrics = Arc::new(CallMetrics::new(1, || 0));
        let frame = FrameClient::new(
            metrics,
            #[cfg(all(target_arch = "wasm32", feature = "wasm-threads"))]
            0,
        );
        let output = Arc::new(Mutex::new(Vec::new()));
        let pixels = [7, 23, 91];
        let image = MatrixImage { pixels: BarryGray::new(&pixels), width: 3, height: 1, stride: 3 };
        let requested = SymbologySet::EMPTY.with(crate::options::Symbology::QrCode);
        frame.begin(image, f64::INFINITY, requested, FrameMode::Scan);
        assert!(frame.submit(read_task(&output, 0), FramePriority::Source));
        assert!(frame.submit(read_task(&output, 1), FramePriority::ReadyDecode));
        assert!(frame.drive_ready());
        assert_eq!(*output.lock().unwrap(), vec![(23, requested.bits())]);
        assert!(!frame.drive_ready());
        assert_eq!(frame.shared.queue.lock().unwrap().sources.len(), 1);
        assert_eq!(frame.shared.queue.lock().unwrap().readers, 0);
        frame.drain();
        assert_eq!(*output.lock().unwrap(), vec![(23, requested.bits()), (7, requested.bits())]);
        for _ in 0..QUEUE_CAPACITY {
            assert!(frame.submit(read_task(&output, 2), FramePriority::Source));
        }
        assert!(!frame.submit(read_task(&output, 2), FramePriority::Source));
        frame.finish(true);
        assert_eq!(output.lock().unwrap().len(), 2);
        assert!(frame.shared.queue.lock().unwrap().root.is_none());
        assert!(!frame.submit(read_task(&output, 0), FramePriority::Source));
        frame.begin(image, f64::INFINITY, requested, FrameMode::DecodeRegions);
        assert!(!frame.submit(read_task(&output, 0), FramePriority::Source));
        assert!(!frame.submit(read_task(&output, 0), FramePriority::OwnerSource));
        assert!(frame.submit(read_task(&output, 2), FramePriority::ReadyDecode));
        frame.finish(false);
        assert_eq!(output.lock().unwrap().last(), Some(&(91, requested.bits())));
        frame.reset();
        frame.begin(image, f64::NEG_INFINITY, requested, FrameMode::Scan);
        assert!(!frame.submit(read_task(&output, 0), FramePriority::ReadyDecode));
        assert!(!frame.drive_ready());
        frame.finish(false);
        frame.begin(image, f64::INFINITY, SymbologySet::EMPTY, FrameMode::Scan);
        assert!(!frame.submit(read_task(&output, 0), FramePriority::Source));
        frame.finish(false);
    }

    /// A helper must find geometry behind both owner-only classes and leave them for the caller.
    #[test]
    fn helpers_skip_decodes_and_structural_sources_to_reach_geometry() {
        let metrics = Arc::new(CallMetrics::new(2, slot));
        let frame = FrameClient::new(
            Arc::clone(&metrics),
            #[cfg(all(target_arch = "wasm32", feature = "wasm-threads"))]
            0,
        );
        let output = Arc::new(Mutex::new(Vec::new()));
        let pixels = [17, 29, 43];
        let image = MatrixImage { pixels: BarryGray::new(&pixels), width: 3, height: 1, stride: 3 };
        let requested = SymbologySet::ALL;
        frame.begin(image, f64::INFINITY, requested, FrameMode::Scan);
        assert!(frame.submit(read_task(&output, 0), FramePriority::OwnerSource));
        assert!(frame.submit(read_task(&output, 1), FramePriority::ReadyDecode));
        assert!(frame.submit(read_task(&output, 2), FramePriority::Source));
        std::thread::scope(|scope| {
            scope.spawn(|| {
                SLOT.with(|slot| slot.set(1));
                assert!(!frame.drive_ready());
                assert!(frame.drive());
                assert!(!frame.drive());
            });
        });
        assert_eq!(*output.lock().unwrap(), [(43, requested.bits())]);
        assert_eq!(metrics.used[0].load(Ordering::Acquire), 0);
        assert_eq!(metrics.used[1].load(Ordering::Acquire), 1);
        assert!(frame.drive());
        assert!(!frame.drive_ready());
        frame.finish(false);
        assert_eq!(*output.lock().unwrap(),
            [(43, requested.bits()), (29, requested.bits()), (17, requested.bits())]);
        assert_eq!(metrics.used[0].load(Ordering::Acquire), 1);
        assert_eq!(metrics.peak.load(Ordering::Acquire), 1);
    }

    /// Regression contract: overlapping localizers use wall union and distinct nested participants.
    #[test]
    fn overlapping_localizers_use_wall_union_and_distinct_nested_participants() {
        SLOT.with(|slot| slot.set(0));
        let metrics = Arc::new(CallMetrics::new(2, slot));
        let frame = FrameClient::new(
            Arc::clone(&metrics),
            #[cfg(all(target_arch = "wasm32", feature = "wasm-threads"))]
            0,
        );
        let entered = Barrier::new(2);
        let release = Barrier::new(2);
        let start = perf_counter();
        std::thread::scope(|scope| {
            let frame = &frame;
            let entered = &entered;
            let release = &release;
            let owner = frame.localization_scope();
            let nested = frame.localization_scope();
            scope.spawn(move || {
                SLOT.with(|slot| slot.set(1));
                let _localizer = frame.localization_scope();
                entered.wait();
                release.wait();
            });
            entered.wait();
            assert_eq!(frame.shared.union.lock().unwrap().active, 3);
            assert_eq!(metrics.active.load(Ordering::Acquire), 2);
            assert_eq!(metrics.peak.load(Ordering::Acquire), 2);
            drop(nested);
            drop(owner);
            assert_eq!(metrics.active.load(Ordering::Acquire), 1);
            release.wait();
        });
        let end = perf_counter();
        assert_eq!(frame.shared.union.lock().unwrap().active, 0);
        assert_eq!(metrics.active.load(Ordering::Acquire), 0);
        let union = frame.localization_ms();
        assert!(union >= 0. && union <= (end - start) * 1000.);
        assert_eq!(metrics.used.iter().filter(|used| used.load(Ordering::Acquire) != 0).count(), 2);
        metrics.reset();
        frame.reset();
        assert_eq!(frame.localization_ms(), 0.);
        assert_eq!(metrics.peak.load(Ordering::Acquire), 0);
    }

    /// Regression contract: a source panic retires its reader before the root is removed.
    #[test]
    fn a_source_panic_retires_its_reader_before_the_root_is_removed() {
        struct PanicAfterPixel;
        impl FrameTask for PanicAfterPixel {
            /// Execute the actor/job exclusively for this invocation; the supplied frame borrow must not be retained.
            fn run(&mut self, image: MatrixImage<'_>, _: f64, _: SymbologySet) {
                assert_eq!(image.pixels.as_slice()[0], 211);
                panic!("injected source failure after an actual borrowed image read");
            }
        }
        let frame = FrameClient::new(
            Arc::new(CallMetrics::new(1, || 0)),
            #[cfg(all(target_arch = "wasm32", feature = "wasm-threads"))]
            0,
        );
        let pixels = [211];
        let image = MatrixImage { pixels: BarryGray::new(&pixels), width: 1, height: 1, stride: 1 };
        frame.begin(image, f64::INFINITY, SymbologySet::ALL, FrameMode::Scan);
        assert!(frame.submit(Arc::new(Mutex::new(PanicAfterPixel)), FramePriority::Source));
        assert!(std::panic::catch_unwind(std::panic::AssertUnwindSafe(||
            frame.finish(false))).is_err());
        let q = frame.shared.queue.lock().unwrap();
        assert!(q.root.is_none());
        assert_eq!(q.readers, 0);
        assert!(q.failed && q.ready.is_empty() && q.sources.is_empty());
    }
}
