// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Process-wide persistent helper pool and frame-reader admission.
//! Registrations share CPU permits but retain their own numerical banks and frame
//! queues. Mutex-protected claims establish reader lifetimes; root retirement
//! cancels unclaimed work and drains claimed readers before releasing pixels.
//! Localization time is the wall-clock union of overlapping scopes, not CPU sums.

//! One process pool: one recognition owner plus C-1 image processing helpers,
//! independent of registration count. Each registration retains bounded numerical
//! banks and two frame queues (128 total admitted actors). On 64-bit targets
//! their handle/priority/identity banks occupy 6 KiB; numerical publication retains its
//! 2048 status/partial slots and 4 MiB matrix payload bank per registration.
//! Actor handles allocate at setup, not per quantum; no pixels/models copy.
//! Scheduler setup adds `(C-1)*size_of::<Condvar>() + 9*C` heap bytes for helper
//! wakes, u64 epochs and bool wait flags, plus one usize wait count in Pool.
//! Each helper caches Arc handles: `size_of::<Arc<ExecutionState>>()` times its
//! Vec capacity in heap bytes, growing only on registration changes.
//! Publication wakes eligible lanes only; permit release wakes only helpers
//! denied CPU admission. Numerical tile sizes and reductions are unchanged.
use super::*;
use crate::options::{ExecutionInfo, FrameMode, SymbologySet};
use std::collections::VecDeque;
use std::{io, num::NonZeroUsize, sync::{OnceLock, Weak}};
#[path = "recognition.rs"]
mod recognition;
use recognition::RecognitionThread;

const FRAME_CAPACITY: usize = 128;
static REGISTRY: Registry = Registry::new();

enum Slot { Empty, Changing, Live(Arc<Pool>) }

/// A separate transition state keeps joins outside *all* locks without
/// allowing two generations of persistent helpers to coexist.
struct Registry {
    cpus: OnceLock<NonZeroUsize>,
    slot: Mutex<Slot>,
    changed: Condvar,
}

impl Registry {
    const fn new() -> Self {
        Self { cpus: OnceLock::new(), slot: Mutex::new(Slot::Empty), changed: Condvar::new() }
    }

    fn available(&self, query: impl FnOnce() -> io::Result<NonZeroUsize>) -> Result<usize, InitError> {
        if let Some(cpus) = self.cpus.get() { return Ok(cpus.get()); }
        let observed = query().map_err(InitError::CpuQuery)?;
        Ok(self.cpus.get_or_init(|| observed).get())
    }

    fn stable_slot(&self) -> MutexGuard<'_, Slot> {
        let slot = self.slot.lock().unwrap_or_else(|e| e.into_inner());
        self.changed.wait_while(slot, |s| matches!(s, Slot::Changing)).unwrap_or_else(|e| e.into_inner())
    }

    fn reserve(&self, options: ExecutionOptions, query: impl FnOnce() -> io::Result<NonZeroUsize>,
        spawn: impl FnMut(Arc<Pool>, usize) -> io::Result<JoinHandle<()>>,
    ) -> Result<Reservation<'_>, InitError> {
        let cpus = self.available(query)?;
        let participants = match options.max_participants {
            0 => cpus.min(2),
            requested if requested <= cpus => requested,
            requested => return Err(InitError::InvalidExecutionOptions { requested, available: cpus }),
        };
        let mut slot = self.stable_slot();
        let pool = if let Slot::Live(pool) = &*slot {
            let mut s = pool.lock();
            if s.failed { return Err(InitError::PoolFailed); }
            s.pending += 1;
            Arc::clone(pool)
        } else {
            *slot = Slot::Changing;
            drop(slot);
            let mut change = Change { registry: self, next: None };
            let pool = Pool::start(cpus, spawn)?;
            pool.lock().pending = 1;
            change.next = Some(Arc::clone(&pool));
            pool
        };
        Ok(Reservation { registry: self, pool, participants, pending: true })
    }

    /// Release exactly one pending reservation or attached owner.
    fn release(&self, pool: &Pool, owner: Option<&Arc<ExecutionState>>) {
        let mut slot = self.stable_slot();
        assert!(matches!(&*slot, Slot::Live(p) if std::ptr::eq(p.as_ref(), pool)));
        let mut s = pool.lock();
        if let Some(owner) = owner {
            s.registrations.retain(|entry| entry.as_ptr() != Arc::as_ptr(owner));
            s.membership = s.membership.wrapping_add(1);
        } else {
            s.pending -= 1;
        }
        let last = s.pending == 0 && s.registrations.is_empty();
        drop(s);
        if last {
            *slot = Slot::Changing;
            drop(slot);
            let _change = Change { registry: self, next: None };
            pool.stop();
        } else if let Some(owner) = owner {
            pool.wake_for(owner.participants);
        }
    }
}

/// Publish only a healthy generation; a failed startup or final join leaves
/// the registry empty and wakes other constructors.
struct Change<'a> { registry: &'a Registry, next: Option<Arc<Pool>> }
impl Drop for Change<'_> {
    fn drop(&mut self) {
        let mut slot = self.registry.slot.lock().unwrap_or_else(|e| e.into_inner());
        *slot = self.next.take().map_or(Slot::Empty, Slot::Live);
        self.registry.changed.notify_all();
    }
}

struct Reservation<'a> {
    registry: &'a Registry, pool: Arc<Pool>, participants: usize, pending: bool,
}
impl Reservation<'_> {
    fn attach(mut self) -> Result<Arc<ExecutionState>, InitError> {
        let state = ExecutionState::new(self.participants, Arc::clone(&self.pool));
        let mut s = self.pool.lock();
        if s.failed { return Err(InitError::PoolFailed); }
        s.registrations.push(Arc::downgrade(&state));
        s.membership = s.membership.wrapping_add(1);
        s.pending -= 1;
        self.pending = false;
        drop(s);
        self.pool.wake_for(self.participants);
        Ok(state)
    }
}
impl Drop for Reservation<'_> {
    fn drop(&mut self) {
        if self.pending { self.registry.release(&self.pool, None); }
    }
}

/// Resolve the cap and register the owner before its workspace is bound.
pub(super) fn register(options: ExecutionOptions) -> Result<Arc<ExecutionState>, InitError> {
    REGISTRY.reserve(options, thread::available_parallelism, |pool, lane| {
        thread::Builder::new().name(format!("barry-shared-{lane}")).spawn(move || worker(pool, lane, worker_scratch))
    })?.attach()
}

pub(super) fn unregister(state: &Arc<ExecutionState>) {
    REGISTRY.release(&state.pool, Some(state));
}

/// Raw immutable frame span valid only until all mutex-counted readers drain.
#[derive(Clone, Copy)]
pub(super) struct FrameBorrow { pixels: *const u8, len: usize, width: i64, height: i64, stride: i64, deadline: f64, requested: SymbologySet }
// SAFETY: this is only the immutable pixel span registered by with_frame. A
// frame claim increments readers under Publication's mutex before copying it;
// root retirement cancels queues and drains readers before removing the span.
unsafe impl Send for FrameBorrow {}
impl FrameBorrow {
    /// Wrap the fixture bytes with explicit dimensions/stride for frame-borrow tests.
    unsafe fn image<'a>(self) -> MatrixImage<'a> {
        MatrixImage { pixels: BarryGray::new(std::slice::from_raw_parts(self.pixels,self.len)), width:self.width, height:self.height, stride:self.stride }
    }
}

/// Per-call participation and union-of-interval localization accounting.
pub(super) struct Metrics {
    /// Number of currently participating owner/helper lanes.
    pub(super) active: usize,
    /// Whether the owner currently holds participation.
    pub(super) owner_active: bool,
    /// Whether a recognition call is currently recording usage.
    pub(super) call_active: bool,
    used: Box<[bool]>, peak: usize,
    localizers: usize,
    /// Nested localization scopes held by the owner; parked ownership pauses their contribution.
    pub(super) owner_depth: usize,
    opened: f64, seconds: f64,
}
impl Metrics {
    /// Allocate per-participant use flags and zero the activity/localization counters.
    pub(super) fn new(cpus:usize) -> Self { Self {active:0,owner_active:false,call_active:false,used:vec![false;cpus].into_boxed_slice(),peak:0,localizers:0,owner_depth:0,opened:0.,seconds:0.} }
    /// Record participation/localization entry and retain the matching retirement obligation.
    pub(super) fn enter(&mut self, lane:usize) {self.active+=1;self.used[lane]=true;self.peak=self.peak.max(self.active);}
    /// Retire one active participant; underflow is an internal invariant violation.
    pub(super) fn leave(&mut self) {assert!(self.active>0);self.active-=1;}
    /// Update union-of-interval localization accounting at the current shared clock time.
    pub(super) fn localization(&mut self,delta:isize) {self.localization_at(delta,perf_counter());}
    /// Update localization activity at an explicit seconds timestamp without summing overlapping scopes.
    fn localization_at(&mut self, delta:isize, now:f64) {
        let before=self.localizers;
        if delta>0 {self.localizers+=delta as usize;} else {self.localizers=self.localizers.checked_sub((-delta) as usize).expect("unbalanced localization interval");}
        if before==0 && self.localizers>0 {self.opened=now;}
        if before>0 && self.localizers==0 {self.seconds+=now-self.opened;}
    }
}

/// Bounded frame queues plus root borrow and in-flight reader accounting.
pub(super) struct FrameState {
    /// Current frame pixel borrow; absent outside the dynamic frame scope.
    pub(super) root:Option<FrameBorrow>, ready:VecDeque<FrameTaskHandle>,
    sources:VecDeque<(FramePriority, FrameTaskHandle)>,
    admitted:Vec<usize>, running:usize, mode:FrameMode, accepting:bool,
    #[cfg(test)]
    trace: Option<(ThreadId, u8)>,
}
impl FrameState {
    /// Reserve bounded frame actor queues and initialize no root or active readers.
    pub(super) fn new() -> Self {
        Self {root:None, ready:VecDeque::with_capacity(FRAME_CAPACITY),
            sources:VecDeque::with_capacity(FRAME_CAPACITY),
            admitted:Vec::with_capacity(FRAME_CAPACITY), running:0, mode:FrameMode::DecodeRegions, accepting:false,
            #[cfg(test)]
            trace: None,
        }
    }
    /// Cancel unclaimed work without treating ordinary cancellation as a fatal recognition error.
    fn cancel(&mut self) {
        self.accepting=false;
        for handle in self.ready.drain(..).chain(self.sources.drain(..).map(|(_, task)| task)) {
            let key=Arc::as_ptr(&handle) as *const () as usize;
            self.admitted.retain(|&id|id!=key);
        }
    }
}

struct Schedule {
    registrations:Vec<Weak<ExecutionState>>, pending:usize, membership:u64,
    epochs:Box<[u64]>, capacity_waiters:Box<[bool]>, ready:usize, failed:bool, shutdown:bool,
}
struct Allocation { active:usize, waiting_helpers:usize }
/// Shared process helper scheduler and CPU-admission permits.
pub(super) struct Pool {
    pub(super) cpus:usize, schedule:Mutex<Schedule>, wake:Condvar, allocation:Mutex<Allocation>, allocation_changed:Condvar,
    helper_wakes:Box<[Condvar]>, handles:Mutex<Vec<JoinHandle<()>>>,
    recognition: OnceLock<RecognitionThread>,
}
impl Pool {
    /// Acquire scheduler/publication state, retaining access for cleanup after mutex poisoning.
    fn lock(&self)->MutexGuard<'_,Schedule> {self.schedule.lock().unwrap_or_else(|e|e.into_inner())}
    /// Wake only helper lanes eligible for this participant limit.
    pub(super) fn wake_for(&self,participants:usize) {
        if participants<=1 {return;}
        let mut s=self.lock();
        for lane in 1..participants {
            s.epochs[lane]=s.epochs[lane].wrapping_add(1);
            self.helper_wakes[lane-1].notify_one();
        }
    }
    /// Wait for a shared CPU permit until the original absolute deadline.
    fn acquire(&self,deadline:f64)->bool {
        let mut n=self.allocation.lock().unwrap_or_else(|e|e.into_inner());
        loop {
            let remaining=deadline-perf_counter();
            if remaining<=0. {return false;}
            if n.active<self.cpus {n.active+=1;return true;}
            n=if deadline.is_finite() {
                self.allocation_changed.wait_timeout(n,std::time::Duration::from_secs_f64(remaining)).unwrap_or_else(|e|e.into_inner()).0
            } else {self.allocation_changed.wait(n).unwrap_or_else(|e|e.into_inner())};
        }
    }
    /// Try to reserve one helper CPU permit without blocking the scheduler.
    fn try_acquire(&self,lane:usize)->bool {
        let mut n=self.allocation.lock().unwrap_or_else(|e|e.into_inner());
        if n.active==self.cpus {
            // Register while holding allocation: release cannot pass between a
            // failed admission and installing its wake obligation.
            let mut s=self.lock();
            if !s.capacity_waiters[lane] {s.capacity_waiters[lane]=true;n.waiting_helpers+=1;}
            false
        } else {n.active+=1;true}
    }
    /// Return a shared CPU permit and wake helpers that were denied admission.
    fn release(&self) {
        let mut n=self.allocation.lock().unwrap_or_else(|e|e.into_inner());
        assert!(n.active>0);n.active-=1;self.allocation_changed.notify_all();
        if n.waiting_helpers>0 {
            let mut s=self.lock();
            for lane in 1..self.cpus {
                if s.capacity_waiters[lane] {
                    s.capacity_waiters[lane]=false;
                    s.epochs[lane]=s.epochs[lane].wrapping_add(1);
                    self.helper_wakes[lane-1].notify_one();
                }
            }
            n.waiting_helpers=0;
        }
    }
    fn empty(cpus: usize) -> Arc<Self> {
        Arc::new(Self {cpus,recognition:OnceLock::new(),schedule:Mutex::new(Schedule {registrations:Vec::new(),pending:0,membership:0,epochs:vec![0;cpus].into_boxed_slice(),capacity_waiters:vec![false;cpus].into_boxed_slice(),ready:0,failed:false,shutdown:false}),wake:Condvar::new(),allocation:Mutex::new(Allocation {active:0,waiting_helpers:0}),allocation_changed:Condvar::new(),helper_wakes:(1..cpus).map(|_|Condvar::new()).collect(),handles:Mutex::new(Vec::with_capacity(cpus-1))})
    }

    /// On failure, signal and join only the threads actually spawned. Never
    /// wait for a readiness signal from a lane that does not exist.
    fn start(cpus: usize, mut spawn: impl FnMut(Arc<Pool>, usize) -> io::Result<JoinHandle<()>>)
        -> Result<Arc<Self>, InitError>
    {
        let pool = Self::empty(cpus);
        struct Startup<'a>(&'a Pool, bool);
        impl Drop for Startup<'_> { fn drop(&mut self) { if !self.1 { self.0.stop(); } } }
        let mut startup = Startup(&pool, false);
        for lane in 1..cpus {
            let handle = spawn(Arc::clone(&pool), lane).map_err(|source| InitError::WorkerSpawn { lane, source })?;
            pool.handles.lock().unwrap_or_else(|e| e.into_inner()).push(handle);
        }
        let s = pool.wake.wait_while(pool.lock(), |s| s.ready < cpus - 1 && !s.failed)
            .unwrap_or_else(|e| e.into_inner());
        if s.failed { return Err(InitError::WorkerSetup); }
        drop(s);
        let owner = RecognitionThread::start().map_err(|source| InitError::WorkerSpawn { lane: 0, source })?;
        assert!(pool.recognition.set(owner).is_ok());
        startup.1 = true;
        drop(startup);
        Ok(pool)
    }
    /// Stop accepting pool work and join initialized helper lanes.
    fn stop(&self) {
        if let Some(owner) = self.recognition.get() { owner.stop(); }
        let handles=std::mem::take(&mut *self.handles.lock().unwrap_or_else(|e|e.into_inner()));
        {let mut s=self.lock();s.shutdown=true;for wake in &self.helper_wakes[..handles.len()] {wake.notify_one();}}
        // A retiring or unpublished pool has no registrations to poison.
        for handle in handles {if handle.join().is_err() {self.lock().failed=true;}}
    }
    /// Retain a fatal failure so future recognition cannot reuse potentially inconsistent scratch.
    fn poison(&self,message:&str) {
        let count={let mut s=self.lock();s.failed=true;s.registrations.len()};
        // No further attach can succeed. Removals shift surviving entries
        // toward zero; visiting backward cannot skip a live registration.
        for index in (0..count).rev() {
            let state={self.lock().registrations.get(index).and_then(Weak::upgrade)};
            if let Some(state)=state {let mut p=state.lock();if p.fatal.is_none(){p.fatal=Some(message.into());}ExecutionState::cancel(&mut p);p.frame.cancel();state.completed.notify_all();}
        }
        self.wake_for(self.cpus);
    }
}

fn worker_scratch() -> DecodeNumericalLane { DecodeNumericalLane::new() }

/// Persistent helper loop: claim eligible work, release publication locks for execution, then publish.
/// Reader retirement and fatal cleanup happen before a registration can release borrowed spans.
fn worker(pool:Arc<Pool>,lane_id:usize,scratch:impl FnOnce()->DecodeNumericalLane) {
    #[cfg(test)]
    crate::execution::trace::enter_helper();
    // Report loss of a starting thread even if scratch setup unwinds. The
    // constructor joins it; invariants in the caller are not wrapped in catch_unwind.
    struct Ready<'a> { pool: &'a Pool, initialized: bool }
    impl Drop for Ready<'_> {
        fn drop(&mut self) {
            let mut s = self.pool.lock();
            if self.initialized { s.ready += 1; } else { s.failed = true; }
            self.pool.wake.notify_all();
        }
    }
    let mut ready = Ready { pool: &pool, initialized: false };
    let mut lane=scratch();
    let mut moments=[0.;3];
    ready.initialized = true;
    drop(ready);
    let mut registrations=Vec::new();
    let mut membership=u64::MAX;
    let mut first=0usize;
    let outcome=catch_unwind(AssertUnwindSafe(||loop {
        let epoch={
            let s=pool.lock();if s.shutdown {break;}
            if membership!=s.membership {
                registrations.clear();
                for entry in &s.registrations {
                    if let Some(state)=entry.upgrade() {
                        if lane_id<state.participants {registrations.push(state);}
                    }
                }
                membership=s.membership;first=0;
            }
            s.epochs[lane_id]
        };
        let mut worked=false;
        // Ineligible lanes never compete for a CPU permit. The cached strong
        // references do not grant reader authority: every claim still locks
        // Publication and checks shutdown, the original deadline and capacity.
        if !registrations.is_empty() && pool.try_acquire(lane_id) {
            'priority: for numerical in [true,false] {
                for offset in 0..registrations.len() {
                    let index=(first+offset)%registrations.len();
                    let state=&registrations[index];
                    if numerical {
                        let Some((slot,id))=state.claim(lane_id,None) else {continue;};
                        let outcome=catch_unwind(AssertUnwindSafe(||unsafe {execute(&*slot.0,id,&mut lane,&mut moments)}));
                        state.finish(id,lane_id,outcome);
                    } else if !run_frame(state,lane_id,FramePriority::Source) {continue;}
                    worked=true;first=(index+1)%registrations.len();break 'priority;
                }
            }
            pool.release();
        }
        if !worked {
            let mut s=pool.lock();
            while !s.shutdown && s.epochs[lane_id]==epoch {
                s=pool.helper_wakes[lane_id-1].wait(s).unwrap_or_else(|e|e.into_inner());
            }
        }
    }));
    if outcome.is_err() {pool.poison("native shared worker scheduler panicked");}
}

impl ExecutionState {
    /// Only the creator (setup, reset and teardown) or the pool's synchronous
    /// recognition lane (while the creator is parked) may use owner state.
    pub(super) fn on_owner(&self) -> bool {
        let current = thread::current().id();
        self.owner == current || self.pool.recognition.get().is_some_and(|lane| lane.id == current)
    }

    /// Acquire owner participation before publishing work on this registration.
    pub(super) fn enter_owner(&self) {
        let deadline={
            let p=self.lock();assert!(!p.metrics.owner_active);
            if p.frame.root.is_some_and(|root|root.requested.is_empty()) {return;}
            p.frame.root.map_or(f64::INFINITY,|root|root.deadline)
        };
        // Retirement needs no computation permit. Keep the frame's original
        // deadline across both initial admission and every parked-owner wait.
        if !self.pool.acquire(deadline) {return;}
        let mut p=self.lock();
        if perf_counter()>=deadline {self.pool.release();return;}
        p.metrics.owner_active=true;p.metrics.enter(0);
        if p.metrics.owner_depth>0 {p.metrics.localization(1);}
    }
    /// Retire owner participation while holding its publication state.
    pub(super) fn leave_owner(&self,p:&mut Publication) {
        if p.metrics.owner_active {if p.metrics.owner_depth>0 {p.metrics.localization(-1);}p.metrics.owner_active=false;p.metrics.leave();self.pool.release();}
    }
    /// Park while work requires allocation, releasing/reacquiring participation around the wait.
    pub(super) fn wait_allocated<'a>(&'a self,mut p:MutexGuard<'a,Publication>)->MutexGuard<'a,Publication> {
        let resume=p.metrics.owner_active;self.leave_owner(&mut p);
        p=self.completed.wait(p).unwrap_or_else(|e|e.into_inner());
        if resume {drop(p);self.enter_owner();self.lock()} else {p}
    }
    /// Optionally cancel queued actors, then wait until all claimed frame readers retire.
    pub(super) fn frame_drain(&self,cancel:bool) {
        loop {
            let mut p=self.lock();if cancel || p.fatal.is_some() || p.shutdown {p.frame.cancel();}
            if p.frame.admitted.is_empty() {break;}
            drop(p);
            if !cancel && (run_frame(self,0,FramePriority::ReadyDecode)||run_frame(self,0,FramePriority::Source)) {continue;}
            let p=self.lock();if p.frame.running>0 {drop(self.wait(p));}
        }
    }
}

/// Claim one prioritized frame actor under reader accounting and retire its borrow after execution.
fn run_frame(state:&ExecutionState,lane:usize,priority:FramePriority)->bool {
    let (handle,root)={
        let mut p=state.lock();
        if p.shutdown || p.fatal.is_some() || p.metrics.active>=state.participants && lane!=0 {return false;}
        let Some(root)=p.frame.root else {return false};
        if perf_counter()>=root.deadline {p.frame.cancel();state.completed.notify_all();return false;}
        if lane==0 && !p.metrics.owner_active {return false;}
        let handle = match (lane, priority) {
            (0, FramePriority::ReadyDecode) => p.frame.ready.pop_front(),
            (0, FramePriority::Source) => p.frame.sources.pop_front().map(|(_, task)| task),
            (_, FramePriority::Source) => {
                let Some(index) = p.frame.sources.iter().position(|(kind, _)| *kind == FramePriority::Source)
                    else { return false; };
                p.frame.sources.remove(index).map(|(_, task)| task)
            }
            _ => None,
        };
        let Some(handle)=handle else {return false};p.frame.running+=1;
        if lane!=0 {p.metrics.enter(lane);}
        (handle,root)
    };
    let outcome=catch_unwind(AssertUnwindSafe(||handle.lock().unwrap_or_else(|e|e.into_inner()).run(unsafe {root.image()},root.deadline,root.requested)));
    let key=Arc::as_ptr(&handle) as *const () as usize;
    let mut p=state.lock();p.frame.running-=1;p.frame.admitted.retain(|&id|id!=key);
    if lane!=0 {p.metrics.leave();}
    if outcome.is_err() {if p.fatal.is_none(){p.fatal=Some("private frame actor panicked".into());}ExecutionState::cancel(&mut p);p.frame.cancel();}
    state.completed.notify_all();true
}

/// Cloneable frame admission handle; queued tasks do not own the current image.
#[derive(Clone)]
pub(crate) struct FrameClient {state:Arc<ExecutionState>}
impl FrameClient {
    /// Try to enqueue a retained frame actor at the requested priority.
    /// False indicates admission failed; successful admission does not transfer pixel ownership.
    pub(crate) fn submit(&self,handle:FrameTaskHandle,priority:FramePriority)->bool {
        let mut p=self.state.lock();
        if p.shutdown || p.fatal.is_some() || !p.frame.accepting {return false;}
        let Some(root)=p.frame.root else {panic!("source submission outside frame root")};
        assert!(p.frame.mode!=FrameMode::DecodeRegions,"source submission during supplied decode");
        if perf_counter()>=root.deadline || root.requested.is_empty() {return false;}
        let key=Arc::as_ptr(&handle) as *const () as usize;
        if p.frame.admitted.len()==FRAME_CAPACITY || p.frame.admitted.contains(&key) {return false;}
        p.frame.admitted.push(key);
        match priority {
            FramePriority::ReadyDecode => p.frame.ready.push_back(handle),
            FramePriority::OwnerSource | FramePriority::Source => p.frame.sources.push_back((priority, handle)),
        }
        drop(p);
        if priority == FramePriority::Source { self.state.pool.wake_for(self.state.participants); }
        true
    }
    /// Retire outstanding claims before any borrowed input or output can be released.
    pub(crate) fn drain(&self) {self.state.require_open();if !self.caller_admitted() {return;}self.state.frame_drain(false);self.state.fatal();}
    /// Execute available frame work on the calling participant; return whether work ran.
    pub(crate) fn drive(&self)->bool {
        self.state.require_open();
        if !self.caller_admitted() {return false;}
        let worked=run_frame(&self.state,0,FramePriority::ReadyDecode)||run_frame(&self.state,0,FramePriority::Source);
        self.state.fatal();worked
    }
    /// Execute ready-priority work on the caller without claiming source exploration.
    pub(crate) fn drive_ready(&self)->bool {
        self.state.require_open();
        if !self.caller_admitted() {return false;}
        let worked=run_frame(&self.state,0,FramePriority::ReadyDecode);
        self.state.fatal();worked
    }
    /// Check whether the calling owner is permitted to drive this registration's frame work.
    fn caller_admitted(&self)->bool {
        let p=self.state.lock();if p.metrics.owner_active {return true;}
        assert!(p.frame.root.is_some_and(|root|root.requested.is_empty() || perf_counter()>=root.deadline),"frame execution outside active call");false
    }
    /// Start a thread-confined localization timing scope; Drop closes the interval.
    /// Overlapping scopes contribute their time union rather than summed CPU durations.
    pub(crate) fn localization_scope(&self)->LocalizationScope {
        let owner=self.state.on_owner();
        let mut p=self.state.lock();
        if owner {p.metrics.owner_depth+=1;if p.metrics.owner_depth==1 && p.metrics.owner_active {p.metrics.localization(1);}}
        else {p.metrics.localization(1);}
        LocalizationScope {state:Arc::clone(&self.state),owner,local:PhantomData}
    }
}
/// Thread-confined RAII guard for union-of-interval localization timing.
pub(crate) struct LocalizationScope {state:Arc<ExecutionState>,owner:bool,local:PhantomData<Rc<()>>}
impl Drop for LocalizationScope {fn drop(&mut self) {let mut p=self.state.lock();if self.owner {assert!(p.metrics.owner_depth>0);p.metrics.owner_depth-=1;if p.metrics.owner_depth==0 && p.metrics.owner_active {p.metrics.localization(-1);}}else{p.metrics.localization(-1);}}}

impl ExecutionOwner {
    /// Return the participant capacity observed by this execution backend.
    #[cfg(test)]
    pub fn available_participants()->usize {REGISTRY.available(thread::available_parallelism).expect("native CPU availability query failed")}
    /// Return a shared admission handle; it does not prolong any frame pixel borrow.
    pub(crate) fn frame_client(&self)->FrameClient {FrameClient {state:Arc::clone(&self.state)}}
    /// Clear per-call usage and localization metrics before the next call.
    pub fn reset_call_metrics(&self) {
        self.state.require_open();let mut p=self.state.lock();assert!(!p.metrics.call_active && p.frame.root.is_none() && p.running==0,"metrics reset with active readers");
        p.metrics.used.fill(false);p.metrics.peak=0;p.metrics.seconds=0.;assert_eq!(p.metrics.localizers,0);assert_eq!(p.metrics.owner_depth,0);
        #[cfg(test)]
        { p.frame.trace = None; }
    }
    /// Snapshot observed execution participation; this is usage metadata, not a speed claim.
    pub fn execution_info(&self)->ExecutionInfo {
        let p=self.state.lock();ExecutionInfo {available_cpus:self.state.pool.cpus,participant_limit:self.state.participants,pool_helpers:self.state.pool.cpus-1,participants_used:p.metrics.used.iter().filter(|&&used|used).count(),peak_participants:p.metrics.peak}
    }
    /// Return observed localization wall time in milliseconds when available.
    pub fn localization_ms(&self)->Option<f64> {
        let p=self.state.lock();Some(if p.frame.mode==FrameMode::DecodeRegions {0.}else{1000.*(p.metrics.seconds+if p.metrics.localizers>0 {perf_counter()-p.metrics.opened}else{0.})})
    }
    /// The public handle stays on its creator. Its parked caller lends the
    /// exclusive workspace and the registration's participant zero to the
    /// process owner. Only the public handle can unregister this state.
    pub(crate) fn recognize_frame(&self, image: MatrixImage<'_>, deadline: f64,
        requested: SymbologySet, mode: FrameMode, body: impl FnOnce() -> i64 + Send) -> Option<i64> {
        self.state.require_open();
        let state = &self.state;
        let lane = state.pool.recognition.get().expect("uninitialized recognition lane");
        lane.run(deadline, move || {
            let call = ExecutionOwner { state: Arc::clone(state), registered: false,
                in_call: Cell::new(false), local: PhantomData };
            #[cfg(test)]
            crate::execution::trace::take();
            let count = call.with_frame(image, deadline, requested, mode, body);
            #[cfg(test)]
            { state.lock().frame.trace = Some((thread::current().id(), crate::execution::trace::take())); }
            count
        })
    }

    #[cfg(test)]
    pub(crate) fn recognition_trace(&self) -> (ThreadId, u8) {
        self.state.lock().frame.trace.expect("no recognized frame")
    }

    /// Borrow the image for the dynamic extent of body under the original deadline.
    /// The root guard cancels pending actors on unwind and drains readers before the
    /// image can leave scope. Queued handles never acquire ownership of the pixels.
    pub fn with_frame<R>(&self,image:MatrixImage<'_>,deadline:f64,requested:SymbologySet,mode:FrameMode,body:impl FnOnce()->R)->R {
        self.state.require_open();assert!(!self.in_call.get(),"reentrant frame call");
        self.reset_call_metrics();
        let pixels=super::image(image.pixels,image.width,image.height,image.stride);
        {let mut p=self.state.lock();assert!(p.frame.root.is_none());p.frame.mode=mode;p.frame.accepting=true;p.frame.root=Some(FrameBorrow {pixels:pixels.ptr,len:pixels.len,width:image.width,height:image.height,stride:image.stride,deadline,requested});}
        struct Root<'a>(&'a ExecutionState);
        impl Drop for Root<'_> {fn drop(&mut self) {self.0.frame_drain(true);self.0.drain(true);let mut p=self.0.lock();p.frame.root=None;if thread::panicking() && p.fatal.is_none() {p.fatal=Some("owner frame call unwound".into());}}}
        let root=Root(&self.state);
        if requested.is_empty() || perf_counter()>=deadline {let result=body();drop(root);return result;}
        let result=self.with_call(|| {let result=body();self.state.frame_drain(false);result});
        drop(root);result
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::{AtomicUsize,Ordering};

    fn cpu_count(n: usize) -> io::Result<NonZeroUsize> { Ok(NonZeroUsize::new(n).unwrap()) }

    /// A real helper, with optional failure at scratch construction and an
    /// exit observation guaranteed even when its initialization unwinds.
    fn counted_helper(pool: Arc<Pool>, lane: usize, fail_setup: bool, exits: &Arc<AtomicUsize>)
        -> io::Result<JoinHandle<()>>
    {
        struct Exit(Arc<AtomicUsize>);
        impl Drop for Exit { fn drop(&mut self) { self.0.fetch_add(1, Ordering::SeqCst); } }
        let exits = Arc::clone(exits);
        thread::Builder::new().spawn(move || {
            let _exit = Exit(exits);
            worker(pool, lane, || {
                assert!(!fail_setup, "injected worker scratch failure");
                worker_scratch()
            });
        })
    }

    #[test]
    fn discovery_retries_only_failures_and_checks_cap_before_spawning() {
        let registry = Registry::new();
        let options = ExecutionOptions { max_participants: 4 };
        let error = registry.reserve(options, || Err(io::Error::from_raw_os_error(13)),
            |_, _| panic!("spawn on CPU query failure")).err().unwrap();
        assert!(std::error::Error::source(&error).is_some());
        assert!(matches!(error, InitError::CpuQuery(e) if e.raw_os_error() == Some(13)));
        let invalid = registry.reserve(options, || cpu_count(3), |_, _| panic!("spawn on invalid cap"));
        assert!(matches!(invalid, Err(InitError::InvalidExecutionOptions { requested: 4, available: 3 })));
        assert!(matches!(*registry.stable_slot(), Slot::Empty));
        assert_eq!(registry.available(|| panic!("successful CPU observation was not cached")).unwrap(), 3);
    }

    #[test]
    fn first_and_second_spawn_and_scratch_failures_join_then_allow_retry() {
        // With three observed CPUs the process pool has two actual helper
        // threads, even if this owner requests only caller participation.
        for (spawn_failure, scratch_failure, started) in [(1, false, 0), (2, false, 1), (0, true, 2)] {
            let registry = Registry::new();
            let exits = Arc::new(AtomicUsize::new(0));
            let options = ExecutionOptions { max_participants: 1 };
            let error = registry.reserve(options, || cpu_count(3), |pool, lane| {
                if lane == spawn_failure { return Err(io::Error::from_raw_os_error(11)); }
                counted_helper(pool, lane, scratch_failure && lane == 2, &exits)
            }).err().expect("injected startup failure was not returned");
            if scratch_failure {
                assert!(matches!(error, InitError::WorkerSetup));
            } else {
                assert!(std::error::Error::source(&error).is_some());
                assert!(matches!(error, InitError::WorkerSpawn { lane, source }
                    if lane == spawn_failure && source.raw_os_error() == Some(11)));
            }
            assert_eq!(exits.load(Ordering::SeqCst), started);
            assert!(matches!(*registry.stable_slot(), Slot::Empty));
            let state = registry.reserve(options, || panic!("CPU capacity was already cached"),
                |pool, lane| counted_helper(pool, lane, false, &exits)).unwrap().attach().unwrap();
            assert_eq!(state.participants, 1);
            assert_eq!(state.pool.lock().ready, 2);
            registry.release(&state.pool, Some(&state));
            assert_eq!(exits.load(Ordering::SeqCst), started + 2);
            assert!(matches!(*registry.stable_slot(), Slot::Empty));
        }
    }

    #[test]
    fn failed_pool_rejects_both_new_reservations_and_pending_attach() {
        let registry = Registry::new();
        let exits = Arc::new(AtomicUsize::new(0));
        let options = ExecutionOptions { max_participants: 0 };
        let owner = registry.reserve(options, || cpu_count(2),
            |pool, lane| counted_helper(pool, lane, false, &exits)).unwrap().attach().unwrap();
        assert_eq!(owner.participants, 2);
        let reserve = || registry.reserve(options, || panic!("repeated CPU query"), |_, _| panic!("second pool"));
        let pending = reserve().unwrap();
        drop(reserve().unwrap());
        assert_eq!(owner.pool.lock().pending, 1);
        owner.pool.poison("injected failure between reserve and attach");
        assert!(matches!(reserve(), Err(InitError::PoolFailed)));
        assert!(owner.lock().fatal.is_some());
        registry.release(&owner.pool, Some(&owner));
        assert_eq!(exits.load(Ordering::SeqCst), 0);
        assert!(matches!(*registry.stable_slot(), Slot::Live(_)));
        assert!(matches!(pending.attach(), Err(InitError::PoolFailed)));
        assert_eq!(exits.load(Ordering::SeqCst), 1);
        assert!(matches!(*registry.stable_slot(), Slot::Empty));
        let next = registry.reserve(options, || panic!("repeated CPU query"),
            |pool, lane| counted_helper(pool, lane, false, &exits)).unwrap().attach().unwrap();
        assert!(!Arc::ptr_eq(&owner.pool, &next.pool));
        registry.release(&next.pool, Some(&next));
        assert_eq!(exits.load(Ordering::SeqCst), 2);
    }

    #[test]
    fn initializing_generation_is_private_and_last_join_holds_no_lock() {
        let registry = Arc::new(Registry::new());
        let (in_scratch, entered) = std::sync::mpsc::channel();
        let (resume, paused) = std::sync::mpsc::channel();
        let (report, observed) = std::sync::mpsc::channel();
        let creator_registry = Arc::clone(&registry);
        let creator = thread::spawn(move || {
            let mut channels = Some((in_scratch, paused, report));
            let state = creator_registry.reserve(ExecutionOptions::default(), || cpu_count(2), |pool, lane| {
                let (in_scratch, paused, report) = channels.take().unwrap();
                let registry = Arc::clone(&creator_registry);
                thread::Builder::new().spawn(move || {
                    worker(Arc::clone(&pool), lane, || {
                        in_scratch.send(()).unwrap();
                        paused.recv().unwrap();
                        worker_scratch()
                    });
                    let retiring = registry.slot.try_lock().is_ok_and(|slot| matches!(*slot, Slot::Changing));
                    let schedule_free = pool.schedule.try_lock().is_ok();
                    let handles_free = pool.handles.try_lock().is_ok();
                    report.send((retiring, schedule_free, handles_free)).unwrap();
                })
            }).unwrap().attach().unwrap();
            creator_registry.release(&state.pool, Some(&state));
        });
        entered.recv().unwrap();
        assert!(matches!(*registry.slot.try_lock().unwrap(), Slot::Changing));
        resume.send(()).unwrap();
        creator.join().unwrap();
        assert_eq!(observed.recv().unwrap(), (true, true, true));
        assert!(matches!(*registry.stable_slot(), Slot::Empty));
    }

    struct ReadTask {value:usize,output:Arc<Mutex<Vec<usize>>>}
    impl FrameTask for ReadTask {
        /// Execute the actor/job exclusively for this invocation; the supplied frame borrow must not be retained.
        fn run(&mut self,image:MatrixImage<'_>,_deadline:f64,requested:SymbologySet) {
            assert_eq!(requested,SymbologySet::ALL);
            self.output.lock().unwrap().push(self.value+usize::from(image.pixels.as_slice()[0]));
        }
    }
    /// Create a reference-counted test actor handle whose output recorder outlives its frame invocation.
    fn task(value:usize,output:&Arc<Mutex<Vec<usize>>>)->FrameTaskHandle {Arc::new(Mutex::new(ReadTask {value,output:Arc::clone(output)}))}
    /// Wrap the fixture bytes with explicit dimensions/stride for frame-borrow tests.
    fn image(pixels:&[u8])->MatrixImage<'_> {MatrixImage {pixels:BarryGray::new(pixels),width:1,height:1,stride:1}}

    /// Regression contract: registrations share helpers and closing one preserves another.
    #[test]
    fn registrations_share_helpers_and_closing_one_preserves_another() {
        let mut first=ExecutionOwner::new(1);let mut second=ExecutionOwner::new(1);
        let pool=Arc::clone(&first.state.pool);
        assert!(Arc::ptr_eq(&pool,&second.state.pool));
        assert_eq!(first.execution_info().pool_helpers,ExecutionOwner::available_participants()-1);
        assert_eq!(first.execution_info().participants_used,0);
        first.close();assert!(!pool.lock().shutdown);
        let output=Arc::new(Mutex::new(Vec::new()));let client=second.frame_client();
        second.with_frame(image(&[7]),f64::INFINITY,SymbologySet::ALL,FrameMode::Scan,|| {
            assert!(client.submit(task(11,&output),FramePriority::Source));
        });
        assert_eq!(*output.lock().unwrap(),[18]);assert_eq!(second.execution_info().participants_used,1);
        second.close();
        // Parallel tests can hold other registrations. Final retirement, when
        // observed here, must already have joined the entire helper set.
        let shared=REGISTRY.stable_slot();
        let retired={let s=pool.lock();s.registrations.is_empty() && s.pending==0};
        if retired {assert!(pool.lock().shutdown);assert!(pool.handles.lock().unwrap().is_empty());}
        drop(shared);
    }

    #[test]
    fn separate_callers_share_the_same_recognition_thread_in_all_modes() {
        let first = ExecutionOwner::new(1);
        let mut observed = None;
        for mode in [FrameMode::Scan, FrameMode::Localize] {
            let id = first.recognize_frame(image(&[3]), f64::INFINITY, SymbologySet::ALL, mode, || {
                let current = thread::current().id();
                assert_eq!(*observed.get_or_insert(current), current);
                11
            });
            assert_eq!(id, Some(11));
        }
        assert_ne!(observed, Some(thread::current().id()));
        let other = thread::spawn(|| {
            let second = ExecutionOwner::new(1);
            let mut observed = None;
            let count = second.recognize_frame(image(&[5]), f64::INFINITY, SymbologySet::ALL,
                FrameMode::DecodeRegions, || { observed = Some(thread::current().id()); 17 });
            assert_eq!(count, Some(17));
            assert_ne!(observed, Some(thread::current().id()));
            observed
        });
        assert_eq!(other.join().unwrap(), observed);
    }

    #[test]
    fn helper_can_overlap_ready_decode_but_cannot_claim_any_recognition() {
        struct Geometry(std::sync::mpsc::Sender<()>, std::sync::mpsc::Receiver<()>);
        impl FrameTask for Geometry {
            fn run(&mut self, _: MatrixImage<'_>, _: f64, _: SymbologySet) {
                self.0.send(()).unwrap();
                self.1.recv_timeout(std::time::Duration::from_secs(5)).unwrap();
            }
        }
        let owner = isolated_owner(2);
        let client = owner.frame_client();
        let output = Arc::new(Mutex::new(Vec::new()));
        owner.with_frame(image(&[3]), f64::INFINITY, SymbologySet::ALL, FrameMode::Scan, || {
            let (entered, running) = std::sync::mpsc::channel();
            let (resume, parked) = std::sync::mpsc::channel();
            assert!(client.submit(task(10, &output), FramePriority::OwnerSource));
            assert!(client.submit(task(20, &output), FramePriority::ReadyDecode));
            assert!(client.submit(Arc::new(Mutex::new(Geometry(entered, parked))), FramePriority::Source));
            let state = Arc::clone(&owner.state);
            let helper = thread::spawn(move || {
                assert!(state.pool.try_acquire(1));
                assert!(!run_frame(&state, 1, FramePriority::ReadyDecode));
                assert!(run_frame(&state, 1, FramePriority::Source));
                assert!(!run_frame(&state, 1, FramePriority::Source));
                state.pool.release();
            });
            running.recv_timeout(std::time::Duration::from_secs(5)).unwrap();
            assert!(client.drive_ready());
            assert_eq!(*output.lock().unwrap(), [23]);
            resume.send(()).unwrap();
            helper.join().unwrap();
            assert!(client.drive());
        });
        assert_eq!(*output.lock().unwrap(), [23, 13]);
        assert_eq!(owner.execution_info().peak_participants, 2);
    }

    /// Regression contract: caller only ready priority backpressure and exact pixel transport.
    #[test]
    fn caller_only_ready_priority_backpressure_and_exact_pixel_transport() {
        let mut owner=ExecutionOwner::new(1);let client=owner.frame_client();let output=Arc::new(Mutex::new(Vec::new()));
        owner.with_frame(image(&[3]),f64::INFINITY,SymbologySet::ALL,FrameMode::Scan,|| {
            let source=task(10,&output);
            assert!(client.submit(Arc::clone(&source),FramePriority::Source));assert!(!client.submit(source,FramePriority::Source));
            assert!(client.submit(task(20,&output),FramePriority::ReadyDecode));
            assert!(client.drive_ready());assert_eq!(*output.lock().unwrap(),[23]);
            assert!(!client.drive_ready());assert_eq!(*output.lock().unwrap(),[23]);
            for id in 0..FRAME_CAPACITY-1 {assert!(client.submit(task(id,&output),FramePriority::Source));}
            assert!(!client.submit(task(999,&output),FramePriority::Source));
            client.drain();assert_eq!(output.lock().unwrap().len(),FRAME_CAPACITY+1);
        });
        assert_eq!(owner.execution_info().participants_used,1);assert_eq!(owner.execution_info().peak_participants,1);owner.close();
    }

    /// Regression contract: publications wake only eligible lanes and release only denied helpers.
    #[test]
    fn publications_wake_only_eligible_lanes_and_release_only_denied_helpers() {
        let owner=isolated_owner(3);let pool=&owner.state.pool;
        pool.wake_for(1);assert_eq!(&*pool.lock().epochs,&[0,0,0]);
        pool.wake_for(2);assert_eq!(&*pool.lock().epochs,&[0,1,0]);
        pool.wake_for(3);assert_eq!(&*pool.lock().epochs,&[0,2,1]);
        for _ in 0..3 {assert!(pool.acquire(f64::INFINITY));}
        assert!(!pool.try_acquire(1));
        assert!(!pool.try_acquire(1)); // Repeated wakes cannot double-count admission waiters.
        assert_eq!(pool.allocation.lock().unwrap().waiting_helpers,1);
        pool.release();assert_eq!(&*pool.lock().epochs,&[0,3,1]);
        assert!(!pool.lock().capacity_waiters[1]);
        pool.release();pool.release();
        assert_eq!(&*pool.lock().epochs,&[0,3,1]);
        let allocation=pool.allocation.lock().unwrap();
        assert_eq!(allocation.active,0);assert_eq!(allocation.waiting_helpers,0);
    }

    /// Regression contract: unwind cancels unclaimed actors and retires root without callbacks.
    #[test]
    fn unwind_cancels_unclaimed_actors_and_retires_root_without_callbacks() {
        let mut owner=ExecutionOwner::new(1);let client=owner.frame_client();let output=Arc::new(Mutex::new(Vec::new()));
        let outcome=catch_unwind(AssertUnwindSafe(||owner.with_frame(image(&[9]),f64::INFINITY,SymbologySet::ALL,FrameMode::Scan,|| {
            assert!(client.submit(task(1,&output),FramePriority::Source));panic!("owner unwind with queued actor");
        })));
        assert!(outcome.is_err());assert!(output.lock().unwrap().is_empty());
        let p=owner.state.lock();
        assert!(p.frame.root.is_none());assert_eq!(p.frame.running,0);assert!(p.frame.admitted.is_empty());assert!(p.fatal.is_some());
        drop(p);owner.close();
    }

    struct ActiveReader {started:std::sync::mpsc::Sender<()>,finished:Arc<AtomicUsize>}
    impl FrameTask for ActiveReader {
        /// Execute the actor/job exclusively for this invocation; the supplied frame borrow must not be retained.
        fn run(&mut self,image:MatrixImage<'_>,_deadline:f64,_requested:SymbologySet) {
            self.started.send(()).unwrap();thread::sleep(std::time::Duration::from_millis(10));
            self.finished.store(usize::from(image.pixels.as_slice()[0]),Ordering::SeqCst);
        }
    }
    /// Regression contract: unwind drains actual helper reader before pixel retirement.
    #[test]
    fn unwind_drains_actual_helper_reader_before_pixel_retirement() {
        if ExecutionOwner::available_participants()<2 {return;}
        let mut owner=ExecutionOwner::new(2);let client=owner.frame_client();
        let (send,receive)=std::sync::mpsc::channel();let finished=Arc::new(AtomicUsize::new(0));
        let task:FrameTaskHandle=Arc::new(Mutex::new(ActiveReader {started:send,finished:Arc::clone(&finished)}));
        let pixels=[71];
        let outcome=catch_unwind(AssertUnwindSafe(||owner.with_frame(image(&pixels),f64::INFINITY,SymbologySet::ALL,FrameMode::Scan,|| {
            assert!(client.submit(task,FramePriority::Source));
            receive.recv_timeout(std::time::Duration::from_secs(10)).expect("helper must claim the pixel reader");
            panic!("owner fails while helper reads");
        })));
        assert!(outcome.is_err());assert_eq!(finished.load(Ordering::SeqCst),71);assert!(owner.state.lock().frame.root.is_none());
        assert_eq!(owner.execution_info().participants_used,2);assert!(owner.execution_info().peak_participants<=2);owner.close();
    }

    /// Regression contract: union counts overlapping helpers and nested owner without cpu sums.
    #[test]
    fn union_counts_overlapping_helpers_and_nested_owner_without_cpu_sums() {
        let mut metrics=Metrics::new(1);
        metrics.localization_at(1,10.);metrics.localization_at(1,12.);metrics.localization_at(1,13.);
        metrics.localization_at(-1,14.);metrics.localization_at(-1,16.);assert_eq!(metrics.seconds,0.);
        metrics.localization_at(-1,19.);assert_eq!(metrics.seconds,9.);
        metrics.localization_at(1,25.);metrics.localization_at(-1,28.);assert_eq!(metrics.seconds,12.);
        let mut owner=ExecutionOwner::new(1);let client=owner.frame_client();
        owner.with_frame(image(&[1]),f64::INFINITY,SymbologySet::ALL,FrameMode::Scan,|| {
            let outer=client.localization_scope();let inner=client.localization_scope();assert_eq!(owner.state.lock().metrics.localizers,1);
            drop(inner);assert_eq!(owner.state.lock().metrics.localizers,1);drop(outer);assert_eq!(owner.state.lock().metrics.localizers,0);
        });
        assert!(owner.localization_ms().unwrap()>=0.);
        owner.with_frame(image(&[1]),f64::INFINITY,SymbologySet::ALL,FrameMode::DecodeRegions,|| {});
        assert_eq!(owner.localization_ms(),Some(0.));owner.reset_call_metrics();assert_eq!(owner.execution_info().participants_used,0);owner.close();
    }

    struct FailingActor;
    impl FrameTask for FailingActor {fn run(&mut self,_image:MatrixImage<'_>,_deadline:f64,_requested:SymbologySet) {panic!("actor fatal");}}
    /// Regression contract: actor failure is fatal drains and preserves other registration.
    #[test]
    fn actor_failure_is_fatal_drains_and_preserves_other_registration() {
        let mut failed=ExecutionOwner::new(1);let mut retained=ExecutionOwner::new(1);let client=failed.frame_client();
        let outcome=catch_unwind(AssertUnwindSafe(||failed.with_frame(image(&[1]),f64::INFINITY,SymbologySet::ALL,FrameMode::Scan,|| {
            assert!(client.submit(Arc::new(Mutex::new(FailingActor)),FramePriority::ReadyDecode));client.drive();
        })));
        assert!(outcome.is_err());assert!(failed.state.lock().frame.root.is_none());
        retained.with_call(|| {});assert_eq!(retained.execution_info().participants_used,1);failed.close();retained.close();
    }

    /// Regression contract: parked owner releases participation and pauses nested localization.
    #[test]
    fn parked_owner_releases_participation_and_pauses_nested_localization() {
        let mut owner=ExecutionOwner::new(1);let client=owner.frame_client();
        owner.with_call(|| {
            let localization=client.localization_scope();
            let state=Arc::clone(&owner.state);
            let mut publication=owner.state.lock();
            let acknowledged=Arc::new(AtomicUsize::new(0));let observed=Arc::clone(&acknowledged);
            let wake=thread::spawn(move|| {
                let p=state.lock();
                assert!(!p.metrics.owner_active);assert_eq!(p.metrics.active,0);
                assert_eq!(p.metrics.owner_depth,1);assert_eq!(p.metrics.localizers,0);
                observed.store(1,Ordering::SeqCst);
                state.completed.notify_all();
            });
            while acknowledged.load(Ordering::SeqCst)==0 {publication=owner.state.wait(publication);}
            assert!(publication.metrics.owner_active);assert_eq!(publication.metrics.active,1);
            assert_eq!(publication.metrics.localizers,1);
            drop(publication);wake.join().unwrap();drop(localization);
        });
        assert_eq!(owner.execution_info().participants_used,1);assert_eq!(owner.execution_info().peak_participants,1);owner.close();
    }

    /// Construct a test-local pool/owner to isolate scheduling assertions from process registrations.
    fn isolated_owner(participants:usize)->ExecutionOwner {
        let pool=Pool::empty(participants);
        ExecutionOwner {state:ExecutionState::new(participants,pool),registered:false,in_call:Cell::new(false),local:PhantomData}
    }

    /// Regression contract: expired reacquisition drains claimed pixels without another cpu permit.
    #[test]
    fn expired_reacquisition_drains_claimed_pixels_without_another_cpu_permit() {
        if ExecutionOwner::available_participants()<2 {return;}
        struct Reader {
            started:std::sync::mpsc::Sender<()>,release:std::sync::mpsc::Receiver<()>,
            output:Arc<AtomicUsize>,
        }
        impl FrameTask for Reader {
            /// Execute the actor/job exclusively for this invocation; the supplied frame borrow must not be retained.
            fn run(&mut self,image:MatrixImage<'_>,_deadline:f64,_requested:SymbologySet) {
                self.started.send(()).unwrap();self.release.recv().unwrap();
                self.output.store(usize::from(image.pixels.as_slice()[0]),Ordering::SeqCst);
            }
        }
        let owner=isolated_owner(2);let client=owner.frame_client();
        let pool=Arc::clone(&owner.state.pool);let output=Arc::new(AtomicUsize::new(0));
        let (started_tx,started_rx)=std::sync::mpsc::channel();
        let (read_tx,read_rx)=std::sync::mpsc::channel();
        let (retired_tx,retired_rx)=std::sync::mpsc::channel();
        let (helper_tx,helper_rx)=std::sync::mpsc::channel();
        let reader:FrameTaskHandle=Arc::new(Mutex::new(Reader {started:started_tx,release:read_rx,output:Arc::clone(&output)}));
        let mut helper=None;let mut blocker=None;
        let deadline=perf_counter()+0.25;
        let finished=owner.with_frame(image(&[73]),deadline,SymbologySet::ALL,FrameMode::Scan,|| {
            assert!(client.submit(reader,FramePriority::Source));
            let state=Arc::clone(&owner.state);
            helper=Some(thread::spawn(move|| {
                assert!(state.pool.acquire(f64::INFINITY));
                let worked=run_frame(&state,1,FramePriority::Source);
                // Hold even the finished reader's permit until retirement, so
                // reacquisition cannot accidentally succeed through that gap.
                let _=helper_rx.recv_timeout(std::time::Duration::from_secs(2));
                state.pool.release();worked
            }));
            started_rx.recv_timeout(std::time::Duration::from_secs(2)).expect("real helper reader must start before expiry");
            let occupied=Arc::clone(&pool);
            blocker=Some(thread::spawn(move|| {
                // This allocation becomes available only when drain parks the
                // owner. Keep both CPU slots occupied past the original expiry.
                assert!(occupied.acquire(f64::INFINITY));
                let remaining=deadline-perf_counter();
                if remaining>0. {thread::sleep(std::time::Duration::from_secs_f64(remaining));}
                read_tx.send(()).unwrap();
                let retired=retired_rx.recv_timeout(std::time::Duration::from_secs(2)).is_ok();
                occupied.release();let _=helper_tx.send(());retired
            }));
            client.drain();
            let p=owner.state.lock();
            (p.metrics.owner_active,p.frame.running,output.load(Ordering::SeqCst))
        });
        let _=retired_tx.send(());
        let retired=blocker.unwrap().join().unwrap();
        assert!(helper.unwrap().join().unwrap());
        assert_eq!(finished,(false,0,73));
        assert!(retired,"expired frame reacquisition waited for unrelated CPU capacity");
        assert!(owner.state.lock().frame.root.is_none());
        assert_eq!(pool.allocation.lock().unwrap().active,0);
    }

    #[test]
    fn active_recognition_waves_reject_helpers_and_cancel_unvisited_jobs() {
        // Force a real helper to probe both the normal FIFO and the owner's
        // explicit target while the publication is live and a permit is free.
        fn probe(state:&Arc<ExecutionState>,target:usize) {
            let state=Arc::clone(state);
            thread::spawn(move || {
                assert!(state.pool.try_acquire(1));
                let stolen=state.claim(1,None).or_else(||state.claim(1,Some(target)));
                if let Some((_,id))=stolen {
                    // Retire even a mistaken claim so a regression fails rather than hanging drain.
                    state.finish(id,1,Err(Box::new("helper claimed recognition")));
                }
                state.pool.release();
                assert!(stolen.is_none());
            }).join().unwrap();
        }

        let owner=isolated_owner(2);
        let mut records=RecordPool::new();
        let inputs=algorithm::decode_run_inputs(&mut records);
        let mut numerics=DecodeNumerics::new(&mut records);
        owner.bind_numerics(&mut numerics);
        // Code 128 "A" with start, checksum, stop and quiet runs.
        let runs=[10.,2.,1.,1.,2.,1.,4.,1.,1.,1.,3.,2.,3.,1.,3.,1.,1.,2.,3.,2.,3.,3.,1.,1.,1.,2.,10.];
        {
            let mut row=inputs.get(&records,0).borrow_mut();
            row.runs[..runs.len()].copy_from_slice(&runs);
            row.reverse_runs[..runs.len()].copy_from_slice(&runs);
            row.reverse_runs[..runs.len()].reverse();
            row.count=runs.len() as i64;
            row.complete=true;
        }
        // Independent Segno Model 2 "12345" from the physical QR regression vectors.
        let modules="fe5bfc10106ea4bb7535dbaaaec17907faafe01800be13e44af3f0eada533c306c91004493f8d2d05436bad4a5d7f22ea2c1043cafe8920";
        let mut pixels=vec![255;116*116];
        let bits=modules.chars().flat_map(|c|(0..4).rev().map(move |b|c.to_digit(16).unwrap()>>b&1));
        for (i,bit) in bits.take(21*21).enumerate() {
            if bit==0 {continue;}
            let x=16+(i%21)*4;
            let y=16+(i/21)*4;
            for row in y..y+4 {pixels[row*116+x..row*116+x+4].fill(0);}
        }
        let image=MatrixImage {pixels:BarryGray::new(&pixels),width:116,height:116,stride:116};
        let epoch=owner.state.pool.lock().epochs[1];
        owner.with_call(|| {
            numerics.begin_patterns(&records,inputs,f64::INFINITY);
            assert!(numerics.await_patterns(&records,0));
            probe(&owner.state,1);
            assert!(numerics.await_patterns(&records,1));
            numerics.end_patterns(&records,true);
            let result=numerics.wave.results.get(&records,10).borrow();
            assert!(result.complete && result.accepted);
            assert_eq!(result.text,"A");
            assert_eq!(numerics.wave.states[30],CANCELLED as i64);
            drop(result);

            numerics.matrix_wave.reset(&records,2);
            {
                let mut region=numerics.matrix_wave.regions.get(&records,0).borrow_mut();
                region.matrix_size=21;
                region.corners.copy_from_slice(&[16.,16.,100.,16.,100.,100.,16.,100.]);
            }
            numerics.begin_matrix(&records,image.pixels,116,116,116,f64::INFINITY);
            probe(&owner.state,0);
            assert!(numerics.await_matrix(&records,image,0));
            numerics.end_matrix(&records,None,true);
            let result=numerics.matrix_wave.results.get(&records,0).borrow();
            assert!(result.complete && result.accepted);
            assert_eq!(result.text,"12345");
            assert_eq!(numerics.matrix_wave.states[1],CANCELLED as i64);
            assert!(!numerics.matrix_wave.results.get(&records,1).borrow().complete);
        });
        assert_eq!(owner.state.pool.lock().epochs[1],epoch);
        assert_eq!(owner.execution_info().participants_used,1);
    }

    /// Regression contract: numerical seed helper tail and failure cleanup retain localization union.
    #[test]
    fn numerical_seed_helper_tail_and_failure_cleanup_retain_localization_union() {
        if ExecutionOwner::available_participants()<2 {return;}
        for fail_after_execution in [false,true] {
            // Isolate scheduling, not execution: the helper below owns a real
            // CPU permit and runs the production publication/claim/leaf/finish.
            let owner=isolated_owner(2);let client=owner.frame_client();
            let pixels:Vec<u8>=(0..64).map(|i|((i%8)*7+(i/8)*11) as u8).collect();
            let mut features=[-1.;6];let mut changes=[-1;4];
            let observation=Arc::new(Mutex::new(None));let observed=Arc::clone(&observation);
            let outcome=catch_unwind(AssertUnwindSafe(||owner.with_frame(
                MatrixImage {pixels:BarryGray::new(&pixels),width:8,height:8,stride:8},
                f64::INFINITY,SymbologySet::ALL,FrameMode::Scan,|| {
                    let mut localization=Some(client.localization_scope());
                    let descriptor=Descriptor {
                        op:Operation::Seeds {pixels:Read::new(&pixels),width:8,height:8,stride:8,
                            forward:true,first_cell:0,cols:1,rows:1,nx:8,ny:8,
                            features:Write::new(&mut features),changes:Write::new(&mut changes)},
                        deadline:f64::INFINITY,requested:SymbologySet::ALL,first:0,stop:1,tile:1,
                    };
                    {let mut p=owner.state.lock();p.jobs=1;p.next=0;p.pattern=false;p.states[0]=QUEUED;
                        ExecutionState::publish(&mut p,BorrowedSlot(&descriptor));}
                    struct Drain<'a>(&'a ExecutionState);
                    impl Drop for Drain<'_> {fn drop(&mut self) {self.0.drain(true);}}
                    let drain=Drain(&owner.state);
                    let state=Arc::clone(&owner.state);
                    let (claimed_tx,claimed_rx)=std::sync::mpsc::channel();
                    let (run_tx,run_rx)=std::sync::mpsc::channel();
                    let helper=thread::spawn(move|| {
                        let mut lane=DecodeNumericalLane::new();let mut moments=[0.;3];
                        assert!(state.pool.acquire(f64::INFINITY));
                        let (slot,id)=state.claim(1,None).expect("helper must claim the numerical publication");
                        let _=claimed_tx.send(());
                        let mut tail=None;
                        let result=catch_unwind(AssertUnwindSafe(|| {
                            run_rx.recv().unwrap();
                            let guard=std::time::Instant::now();
                            loop {
                                let p=state.lock();
                                if !p.metrics.owner_active {
                                    tail=Some((p.metrics.active,p.metrics.localizers,p.metrics.owner_depth));
                                    break;
                                }
                                drop(p);
                                assert!(guard.elapsed()<std::time::Duration::from_secs(2),"owner must park while draining its helper");
                                thread::yield_now();
                            }
                            let result=unsafe {execute(&*slot.0,id,&mut lane,&mut moments)};
                            if fail_after_execution {panic!("failure after real seed feature execution");}
                            result
                        }));
                        state.finish(id,1,result);state.pool.release();
                        *observed.lock().unwrap()=tail;
                    });
                    claimed_rx.recv_timeout(std::time::Duration::from_secs(10)).expect("helper must claim before owner drains");
                    // Cleanup may outlive the owner localization scope. The
                    // publication must still attribute its executing reader.
                    if fail_after_execution {drop(localization.take());}
                    run_tx.send(()).unwrap();
                    owner.state.drain(true);
                    helper.join().unwrap();
                    drop(localization);
                    drop(drain);
                    let p=owner.state.lock();
                    assert!(p.slot.is_none());assert_eq!(p.running,0);
                    assert!(!p.numerical_localization);assert_eq!(p.metrics.localizers,0);
                    assert_eq!(p.states[0],if fail_after_execution {CANCELLED}else{COMPLETE});
                })));
            assert_eq!(outcome.is_err(),fail_after_execution);
            assert_eq!(*observation.lock().unwrap(),Some((1,1,usize::from(!fail_after_execution))));
            // Independent affine-image gradients: 64 samples of gx=7, gy=11.
            assert_eq!(features,[3136.,4928.,7744.,-1.,-1.,-1.]);assert_eq!(changes,[0,0,-1,-1]);
            let p=owner.state.lock();
            assert!(p.frame.root.is_none());assert_eq!(p.metrics.localizers,0);
            assert_eq!(p.metrics.active,0);assert_eq!(p.metrics.owner_depth,0);
            assert_eq!(p.fatal.is_some(),fail_after_execution);
            drop(p);assert!(owner.localization_ms().unwrap()>0.);
            assert_eq!(owner.state.pool.allocation.lock().unwrap().active,0);
        }
    }

    /// Regression contract: isolated helper startup and final shutdown join every initialized lane.
    #[test]
    fn isolated_helper_startup_and_final_shutdown_join_every_initialized_lane() {
        let cpus=2.min(ExecutionOwner::available_participants());
        let pool=Pool::empty(cpus);
        struct Stop(Arc<Pool>);
        impl Drop for Stop {fn drop(&mut self) {self.0.stop();}}
        let stop=Stop(Arc::clone(&pool));
        for lane in 1..cpus {let shared=Arc::clone(&pool);pool.handles.lock().unwrap().push(thread::spawn(move||worker(shared,lane,worker_scratch)));}
        {let mut s=pool.lock();while s.ready<cpus-1 {s=pool.wake.wait(s).unwrap();}assert!(!s.failed);}
        assert_eq!(pool.handles.lock().unwrap().len(),cpus-1);
        drop(stop);
        assert!(pool.acquire(f64::INFINITY));
        for lane in 1..cpus {assert!(pool.try_acquire(lane));}
        if cpus>1 {assert!(!pool.try_acquire(cpus-1));}
        for _ in 0..cpus {pool.release();}
        assert!(pool.lock().shutdown);assert!(pool.handles.lock().unwrap().is_empty());
    }

    /// Regression contract: expired and empty frames publish no source readers and reset usage.
    #[test]
    fn expired_and_empty_frames_publish_no_source_readers_and_reset_usage() {
        let mut owner=ExecutionOwner::new(1);let client=owner.frame_client();let output=Arc::new(Mutex::new(Vec::new()));
        owner.with_frame(image(&[11]),f64::NEG_INFINITY,SymbologySet::ALL,FrameMode::Scan,|| {
            assert!(!client.submit(task(9,&output),FramePriority::Source));assert!(!client.drive());
        });
        owner.with_frame(image(&[11]),f64::INFINITY,SymbologySet::EMPTY,FrameMode::Localize,|| {
            assert!(!client.submit(task(9,&output),FramePriority::Source));assert!(!client.drive());
        });
        assert!(output.lock().unwrap().is_empty());assert!(owner.state.lock().frame.root.is_none());
        assert_eq!(owner.execution_info().participants_used,0);assert_eq!(owner.execution_info().peak_participants,0);assert_eq!(owner.localization_ms(),Some(0.));owner.close();
    }

    /// Regression contract: exhausted shared cpu gate retires expired frame without a permit.
    #[test]
    fn exhausted_shared_cpu_gate_retires_expired_frame_without_a_permit() {
        let mut retained = ExecutionOwner::new(1);
        let pool = Arc::clone(&retained.state.pool);
        for _ in 0..pool.cpus { assert!(pool.acquire(f64::INFINITY)); }
        let (ready_tx, ready_rx) = std::sync::mpsc::channel();
        let (done_tx, done_rx) = std::sync::mpsc::channel();
        let call = thread::spawn(move || {
            let mut owner = ExecutionOwner::new(1);
            let deadline = perf_counter() + 0.02;
            ready_tx.send(()).unwrap();
            owner.with_frame(image(&[1]), deadline, SymbologySet::ALL, FrameMode::Scan, || {
                assert!(perf_counter() >= deadline);
            });
            let info = owner.execution_info();
            owner.close();
            done_tx.send(info).unwrap();
        });
        ready_rx.recv().unwrap();
        // Keep the gate exhausted throughout expiry. The timeout is a generous
        // deadlock guard, not a scanner hard-real-time latency assertion.
        let retired = done_rx.recv_timeout(std::time::Duration::from_secs(2));
        for _ in 0..pool.cpus { pool.release(); }
        call.join().unwrap();
        retained.close();
        let info = retired.expect("expired frame waited for an unrelated CPU permit");
        assert_eq!(info.participants_used, 0);
        assert_eq!(info.peak_participants, 0);
    }

    /// Regression contract: concurrent owners share pool and keep distinct participants within limit.
    #[test]
    fn concurrent_owners_share_pool_and_keep_distinct_participants_within_limit() {
        let participants=2.min(ExecutionOwner::available_participants());
        let start=Arc::new(std::sync::Barrier::new(2));
        let mut handles=Vec::new();
        for _ in 0..2 {
            let start=Arc::clone(&start);
            handles.push(thread::spawn(move|| {
                let mut owner=ExecutionOwner::new(participants);let client=owner.frame_client();
                let identity=Arc::as_ptr(&owner.state.pool) as usize;
                let output=Arc::new(Mutex::new(Vec::new()));
                let tasks:Vec<_>=(0..64).map(|id|task(id,&output)).collect();
                start.wait();
                owner.with_frame(image(&[5]),f64::INFINITY,SymbologySet::ALL,FrameMode::Scan,|| {
                    for handle in tasks {assert!(client.submit(handle,FramePriority::Source));}
                    client.drain();
                });
                let info=owner.execution_info();assert_eq!(output.lock().unwrap().len(),64);
                assert!((1..=participants).contains(&info.participants_used));assert!((1..=participants).contains(&info.peak_participants));
                owner.close();(identity,info)
            }));
        }
        let first=handles.remove(0).join().unwrap();let second=handles.remove(0).join().unwrap();
        assert_eq!(first.0,second.0);assert_eq!(first.1.pool_helpers,second.1.pool_helpers);
    }
}
