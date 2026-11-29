// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors.
//! The local tensor proposes a facing normal, not a guard or payload. Only valid original bytes contribute; relative coherence can select this local estimate while longitudinal contacts provide the alternative support.
//! Local original-byte structure tensor for framing proposals only.
use super::search::TrackedSeed;
use crate::execution::MatrixImage;

/// Compare the caller's absolute clock deadline without granting a fresh budget.
#[inline]
fn expired(deadline: f64) -> bool {
    crate::clock::perf_counter() >= deadline
}

/// Read one original image byte with checked coordinates and arithmetic; padding and outside coordinates yield `None`.
#[inline]
fn byte(image: MatrixImage<'_>, x: i64, y: i64) -> Option<i64> {
    if x < 0 || y < 0 || x >= image.width || y >= image.height {
        return None;
    }
    let index = y.checked_mul(image.stride)?.checked_add(x)?;
    image.pixels.as_slice().get(usize::try_from(index).ok()?).map(|&v| i64::from(v))
}

/// Local tensor normal and relative coherence, used only as a framing proposal.
#[derive(Clone, Copy)]
pub(super) struct SourceNormal {
    /// Unit facing vector in original-image `[x,y]` coordinates; cardinal for raw observations and physical normal for tracked/tensor support.
    pub direction: [f64; 2],
    /// Relative tensor coherence: twice the eigenvalue separation is at least the trace; not absolute contrast or acceptance.
    pub dominant: bool,
}

/// Form a weighted local structure tensor and orient its major eigenvector toward the original contact. Degenerate, invalid or expired source yields no normal.
pub(super) fn source_normal(
    image: MatrixImage<'_>,
    seed: TrackedSeed,
    deadline: f64,
) -> Option<SourceNormal> {
    let raw = seed.observation;
    if deadline.is_nan()
        || expired(deadline)
        || image.width <= 0
        || image.height <= 0
        || image.stride < image.width
        || !raw.point.iter().chain(raw.direction.iter()).all(|v| v.is_finite())
        // Beyond this margin the entire 7x7 neighbourhood is outside source.
        || raw.point[0] < -3.
        || raw.point[1] < -3.
        || raw.point[0] > image.width as f64 + 3.
        || raw.point[1] > image.height as f64 + 3.
    {
        return None;
    }
    let centre = [raw.point[0].floor() as i64, raw.point[1].floor() as i64];
    const WEIGHTS: [i64; 5] = [1, 4, 6, 4, 1];
    let (mut xx, mut xy, mut yy) = (0i64, 0i64, 0i64);
    for j in 0..5 {
        for i in 0..5 {
            // At most sixteen derivative positions (64 source bytes) per poll.
            if (j * 5 + i) % 16 == 0 && expired(deadline) {
                return None;
            }
            let x = centre[0].checked_add(i as i64 - 2)?;
            let y = centre[1].checked_add(j as i64 - 2)?;
            let values = (
                byte(image, x.checked_sub(1)?, y),
                byte(image, x.checked_add(1)?, y),
                byte(image, x, y.checked_sub(1)?),
                byte(image, x, y.checked_add(1)?),
            );
            if let (Some(left), Some(right), Some(top), Some(bottom)) = values {
                let dx = right - left;
                let dy = bottom - top;
                let weight = WEIGHTS[i] * WEIGHTS[j];
                // |dx|,|dy| <=255 and sum(weights)=256: each absolute
                // tensor sum is <=16,646,400, exactly represented in i64.
                xx += weight * dx * dx;
                xy += weight * dx * dy;
                yy += weight * dy * dy;
            }
        }
    }
    let (a, b, c) = (xx as f64, xy as f64, yy as f64);
    let difference = a - c;
    let discriminant = difference.hypot(2. * b);
    if discriminant == 0. || !discriminant.is_finite() {
        return None;
    }
    // Choose the non-cancelling component of the major eigenvector.
    let vector = if difference >= 0. {
        [difference + discriminant, 2. * b]
    } else {
        [2. * b, discriminant - difference]
    };
    let length = vector[0].hypot(vector[1]);
    if length == 0. || !length.is_finite() {
        return None;
    }
    let mut normal = [vector[0] / length, vector[1] / length];
    let dot = normal[0] * raw.direction[0] + normal[1] * raw.direction[1];
    if !dot.is_finite() || dot == 0. || expired(deadline) {
        return None;
    }
    if dot < 0. {
        normal = [-normal[0], -normal[1]];
    }
    Some(SourceNormal {
        direction: normal,
        // Relative tensor coherence, not an absolute contrast/acceptance gate.
        dominant: 2. * discriminant >= a + c,
    })
}
