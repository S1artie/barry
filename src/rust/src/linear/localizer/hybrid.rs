// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors.
//! The tensor nominates work. Only signed scan tracks can publish geometry.
use super::{iou, scan_tracks, tensor, Candidate, Image, Quad, DUPLICATE_IOU};
use crate::clock::perf_counter;

const MAX_HINTS: usize = 24;
const ALREADY_COVERED: f64 = 0.75;
const REPEATED_HINT: f64 = 0.80;

/// The prefix is the unmodified whole-frame result. It gets priority at the cap.
/// Only the private adapter instantiates the original non-retail strategy.
pub(crate) fn detect<const RETAIL: bool>(image: Image<'_>, deadline: f64) -> (Vec<Candidate>, usize) {
    let mut tracks = scan_tracks::detect(image, deadline);
    let primary_count = tracks.len();
    if perf_counter() >= deadline {
        return (tracks, primary_count);
    }

    let mut hints = tensor::detect_hints(image, RETAIL.then_some(tracks.as_slice()), deadline);
    hints.sort_unstable_by(|a, b| b.score.total_cmp(&a.score));
    let mut attempted = [[[0.0; 2]; 4]; MAX_HINTS];
    let mut attempts = 0;
    for Candidate { corners, .. } in hints {
        if attempts == MAX_HINTS || perf_counter() >= deadline {
            break;
        }
        if covered(&tracks, &corners, ALREADY_COVERED)
            || attempted[..attempts].iter().any(|other| iou(other, &corners) >= REPEATED_HINT)
        {
            continue;
        }
        attempted[attempts] = corners;
        attempts += 1;
        let recovered = if RETAIL {
            scan_tracks::recover_retail(image, corners, deadline)
        } else {
            scan_tracks::recover(image, corners, deadline)
        };
        if let Some(recovered) = recovered {
            if !covered(&tracks, &recovered.corners, DUPLICATE_IOU) {
                tracks.push(recovered);
            }
        }
    }
    (tracks, primary_count)
}

fn covered(tracks: &[Candidate], quad: &Quad, threshold: f64) -> bool {
    tracks.iter().any(|track| iou(&track.corners, quad) >= threshold)
}
