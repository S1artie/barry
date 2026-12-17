// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! One synchronous recognition lane per native pool. Waiting registrations keep
//! their frames on their own stacks; only the admitted caller publishes a borrow.

use crate::clock::perf_counter;
use std::io;
use std::panic::{catch_unwind, resume_unwind, AssertUnwindSafe};
use std::sync::{Arc, Condvar, Mutex};
use std::thread::{self, JoinHandle, ThreadId};
use std::time::Duration;

struct Request {
    body: *mut (),
    invoke: unsafe fn(*mut ()) -> i64,
    deadline: f64,
}

// SAFETY: run publishes only a Send closure with exclusive access to its
// captures. The submitting thread cannot leave the scope until the lane has
// surrendered the borrow, including when the closure panics or expires.
unsafe impl Send for Request {}

unsafe fn invoke<F: FnOnce() -> i64 + Send>(body: *mut ()) -> i64 {
    // SAFETY: the single consumer takes this request exactly once under the
    // mailbox lock. The option remains on its submitting thread's stack.
    let body = unsafe { &mut *body.cast::<Option<F>>() };
    body.take().expect("recognition request already taken")()
}

enum Slot {
    Idle,
    Pending(Request),
    Running,
    Finished(thread::Result<Option<i64>>),
    Stop,
}

struct Mailbox {
    slot: Mutex<Slot>,
    available: Condvar,
    work: Condvar,
    returned: Condvar,
}

impl Mailbox {
    fn serve(&self) {
        let mut slot = self.slot.lock().unwrap_or_else(|e| e.into_inner());
        loop {
            slot = self.work.wait_while(slot, |s| !matches!(s, Slot::Pending(_) | Slot::Stop))
                .unwrap_or_else(|e| e.into_inner());
            if matches!(*slot, Slot::Stop) { return; }
            let Slot::Pending(request) = std::mem::replace(&mut *slot, Slot::Running) else { unreachable!() };
            drop(slot);
            let result = catch_unwind(AssertUnwindSafe(|| {
                // SAFETY: run keeps the stack borrow live through Finished. No
                // other consumer can see this request, and none is retained.
                (perf_counter() < request.deadline).then(|| unsafe { (request.invoke)(request.body) })
            }));
            slot = self.slot.lock().unwrap_or_else(|e| e.into_inner());
            *slot = Slot::Finished(result);
            self.returned.notify_one();
        }
    }
}

pub(super) struct RecognitionThread {
    pub(super) id: ThreadId,
    mailbox: Arc<Mailbox>,
    handle: Mutex<Option<JoinHandle<()>>>,
}

impl RecognitionThread {
    pub(super) fn start() -> io::Result<Self> {
        let mailbox = Arc::new(Mailbox {
            slot: Mutex::new(Slot::Idle), available: Condvar::new(),
            work: Condvar::new(), returned: Condvar::new(),
        });
        let worker = Arc::clone(&mailbox);
        let handle = thread::Builder::new().name("barry-recognition".into())
            .stack_size(4 * 1024 * 1024).spawn(move || worker.serve())?;
        Ok(Self { id: handle.thread().id(), mailbox, handle: Mutex::new(Some(handle)) })
    }

    /// Expiry before admission publishes nothing. After admission the caller
    /// must wait for actual retirement, never abandon a live image reader.
    pub(super) fn run<F: FnOnce() -> i64 + Send>(&self, deadline: f64, body: F) -> Option<i64> {
        let mailbox = &self.mailbox;
        let mut slot = mailbox.slot.lock().unwrap_or_else(|e| e.into_inner());
        loop {
            let remaining = deadline - perf_counter();
            if remaining <= 0. { return None; }
            if matches!(*slot, Slot::Idle) { break; }
            slot = if deadline.is_finite() {
                mailbox.available.wait_timeout(slot, Duration::from_secs_f64(remaining))
                    .unwrap_or_else(|e| e.into_inner()).0
            } else {
                mailbox.available.wait(slot).unwrap_or_else(|e| e.into_inner())
            };
        }
        let mut body = Some(body);
        *slot = Slot::Pending(Request {
            body: std::ptr::from_mut(&mut body).cast(), invoke: invoke::<F>, deadline,
        });
        // No timeouts, user code or fallible exits between publication and
        // retirement. Only this caller waits on returned or consumes its result.
        mailbox.work.notify_one();
        slot = mailbox.returned.wait_while(slot, |s| !matches!(s, Slot::Finished(_)))
            .unwrap_or_else(|e| e.into_inner());
        let Slot::Finished(result) = std::mem::replace(&mut *slot, Slot::Idle) else { unreachable!() };
        mailbox.available.notify_all();
        drop(slot);
        match result { Ok(value) => value, Err(panic) => resume_unwind(panic) }
    }

    /// Called only after the last registration has drained, or startup failed.
    pub(super) fn stop(&self) {
        let Some(handle) = self.handle.lock().unwrap_or_else(|e| e.into_inner()).take() else { return };
        *self.mailbox.slot.lock().unwrap_or_else(|e| e.into_inner()) = Slot::Stop;
        self.mailbox.work.notify_one();
        handle.join().expect("recognition lane exited unexpectedly");
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::mpsc;

    #[test]
    fn blocked_request_expires_without_running_and_panic_returns_to_its_submitter() {
        let owner = RecognitionThread::start().unwrap();
        let (entered, running) = mpsc::channel();
        let (release, parked) = mpsc::channel();
        thread::scope(|scope| {
            let lane = &owner;
            let active = scope.spawn(move || lane.run(f64::INFINITY, move || {
                entered.send(thread::current().id()).unwrap();
                parked.recv_timeout(Duration::from_secs(5)).unwrap();
                42
            }));
            let id = running.recv().unwrap();
            let mut attempts = 0;
            let expired = owner.run(perf_counter() + 0.01, || { attempts += 1; 0 });
            release.send(()).unwrap();
            assert_eq!(id, owner.id);
            assert_eq!(expired, None);
            assert_eq!(attempts, 0);
            assert_eq!(active.join().unwrap(), Some(42));
        });
        let panic = catch_unwind(|| owner.run(f64::INFINITY, || panic!("failed frame")));
        assert_eq!(panic.unwrap_err().downcast_ref::<&str>(), Some(&"failed frame"));
        let mut identity = None;
        assert_eq!(owner.run(f64::INFINITY, || { identity = Some(thread::current().id()); 7 }), Some(7));
        assert_eq!(identity, Some(owner.id));
        owner.stop();
    }
}
