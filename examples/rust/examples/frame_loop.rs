// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

use std::error::Error;
use std::sync::mpsc::{sync_channel, Receiver, SyncSender, TrySendError};
use std::thread;
use std::time::{Duration, Instant};

use barry::{DecodingResult, GrayFrame, InitError, Pdf417Subtype, ScanError, ScanOptions, Scanner,
    Symbology, SymbologySelection, SymbologySet};

// A 2×2 crop at (1, 1) of a 3×3 parent with two padding bytes between rows.
// The plane ends at the parent's last visible pixel, not the end of a padded row.
const STRIDE: usize = 5;
const LEFT: usize = 1;
const TOP: usize = 1;

struct Job {
    id: u64,
    submitted: Instant,
    plane: Vec<u8>, // ownership crosses threads; a camera could move a buffer lease instead
    options: ScanOptions, // the settings snapshot for this frame, not mutable UI settings
}

impl Job {
    fn blank(id: u64, options: ScanOptions) -> Self {
        Self { id, plane: vec![255; 2 * STRIDE + 3], options, submitted: Instant::now() }
    }

    fn view(&self) -> Result<GrayFrame<'_>, ScanError> {
        let crop = self.plane.get(TOP * STRIDE + LEFT..).ok_or(ScanError::BufferTooSmall)?;
        GrayFrame::strided(crop, 2, 2, STRIDE)
    }
}

struct Reply {
    id: u64,
    age_at_dispatch: Duration,
    result: Result<DecodingResult, ScanError>,
}

fn worker(jobs: Receiver<Job>, replies: SyncSender<Reply>) -> Result<(), InitError> {
    let mut scanner = Scanner::try_new()?;
    print!("Available families:");
    for family in scanner.supported_symbologies().iter() {
        print!(" {}", family.as_str());
    }
    println!();
    for job in jobs {
        let age_at_dispatch = job.submitted.elapsed();
        let result = job.view().and_then(|frame| scanner.scan_frame(frame, job.options));
        let reply = Reply { id: job.id, age_at_dispatch, result };
        // Drop/recycle the input before waiting for the UI: the snapshot owns its records.
        drop(job);
        if replies.send(reply).is_err() { break; }
    }
    Ok(()) // sender closed: admitted work has drained; drop scanner on its creator thread
}

// None explicitly selects Unlimited. Never truncate a positive timeout to the zero sentinel.
fn budget_ms(timeout: Option<Duration>) -> Result<u64, &'static str> {
    match timeout {
        None => Ok(0),
        Some(value) if value.is_zero() => Err("a finite budget must be positive"),
        Some(value) => value.as_nanos().div_ceil(1_000_000).try_into()
            .map_err(|_| "budget does not fit u64 milliseconds"),
    }
}

fn preview(jobs: &SyncSender<Job>, job: Job) -> Result<bool, &'static str> {
    match jobs.try_send(job) {
        Ok(()) => Ok(true),
        Err(TrySendError::Full(_)) => Ok(false), // drop this new preview, never an admitted job
        Err(TrySendError::Disconnected(_)) => Err("frame worker disconnected"),
    }
}

type AppResult<T> = Result<T, Box<dyn Error>>;

fn next_result(replies: &Receiver<Reply>, expected_id: u64) -> AppResult<DecodingResult> {
    let reply = replies.recv()?;
    if reply.id != expected_id { return Err("result for a different frame".into()); }
    let result = reply.result?;
    for record in &result.barcodes {
        // On a preview, draw only on the matching analyzed parent frame/transform.
        let parent_corners = std::array::from_fn::<_, 4, _>(|i| (
            record.corners[2 * i] + LEFT as f64, record.corners[2 * i + 1] + TOP as f64,
        ));
        println!("frame {}: {:?} at {parent_corners:?}", reply.id, record.text_view());
    }
    println!("frame {}: queue age {:?}, API {:.3} ms, records {}, complete {}, stop {:?}",
        reply.id, reply.age_at_dispatch, result.elapsed_ms, result.barcodes.len(),
        result.complete, result.stop_reason);
    Ok(result)
}

fn submit_and_collect(jobs: SyncSender<Job>, replies: Receiver<Reply>) -> AppResult<[DecodingResult; 2]> {
    // Batch work applies backpressure; a missing receiver is an error, never a drop policy.
    let mut short = Job::blank(0, ScanOptions::default());
    short.plane.pop();
    jobs.send(short)?;
    let rejected = replies.recv()?;
    if rejected.id != 0 || !matches!(rejected.result, Err(ScanError::BufferTooSmall)) {
        return Err("short frame was not rejected as expected".into());
    }
    println!("frame 0: rejected short plane; sending the next frame to the same owner");

    let micro_pdf = SymbologySelection {
        pdf417_subtypes: [Pdf417Subtype::MicroPdf417].into_iter().collect(),
        ..[Symbology::Pdf417].into_iter().collect::<SymbologySet>().into()
    };
    jobs.send(Job::blank(1, ScanOptions {
        symbologies: Some(micro_pdf), budget_ms: budget_ms(Some(Duration::from_micros(500)))?,
        ..ScanOptions::default()
    }))?;
    jobs.send(Job::blank(2, ScanOptions {
        symbologies: Some(SymbologySet::EMPTY.into()), ..ScanOptions::default()
    }))?;
    let admitted = preview(&jobs, Job::blank(3, ScanOptions::default()))?;
    if !admitted { println!("frame 3: preview queue full; dropped"); }
    drop(jobs); // stop admission before collecting the remaining snapshots and joining

    let first = next_result(&replies, 1)?;
    let second = next_result(&replies, 2)?;
    if admitted { next_result(&replies, 3)?; }
    Ok([first, second])
}

fn run() -> AppResult<[DecodingResult; 2]> {
    let (jobs, input) = sync_channel(1);
    let (output, replies) = sync_channel(1);
    thread::scope(|scope| {
        let owner = thread::Builder::new().name("barry-frames".into())
            .spawn_scoped(scope, move || worker(input, output))?;
        let retained = submit_and_collect(jobs, replies);
        // On error the channel ends have also been dropped. Prefer the real startup/panic
        // cause over the resulting disconnect. Never reuse a panicked owner or replay jobs.
        owner.join().map_err(|_| "frame worker panicked; owner discarded")??;
        retained
    })
}

fn main() -> AppResult<()> {
    if std::env::args_os().len() != 1 { return Err("Usage: frame_loop".into()); }
    let [first, second] = run()?;
    println!("After join: frame 1 {:?}, frame 2 {:?}", first.stop_reason, second.stop_reason);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use barry::LocalizationStop;

    #[test]
    fn independent_results_after_bad_frame_and_draining_join() {
        let [first, second] = run().unwrap();
        assert!(first.barcodes.is_empty() && !first.complete);
        assert_eq!(first.stop_reason, LocalizationStop::Deadline);
        assert!(second.barcodes.is_empty() && second.complete);
        assert_eq!(second.stop_reason, LocalizationStop::Complete);
    }

    #[test]
    fn preview_full_does_not_displace_admitted_job() {
        let (jobs, input) = sync_channel(1);
        jobs.send(Job::blank(1, ScanOptions::default())).unwrap();
        assert!(!preview(&jobs, Job::blank(2, ScanOptions::default())).unwrap());
        drop(jobs);
        assert_eq!(input.recv().unwrap().id, 1);
        assert!(input.recv().is_err());
    }

    #[test]
    fn finite_budget_never_becomes_unlimited() {
        assert_eq!(budget_ms(None), Ok(0));
        assert!(budget_ms(Some(Duration::ZERO)).is_err());
        assert_eq!(budget_ms(Some(Duration::from_nanos(1))), Ok(1));
        assert_eq!(budget_ms(Some(Duration::from_millis(5))), Ok(5));
        assert_eq!(budget_ms(Some(Duration::from_micros(5_001))), Ok(6));
        assert!(budget_ms(Some(Duration::MAX)).is_err());
    }
}
