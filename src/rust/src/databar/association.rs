// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

//! DataBar-primary coordinate association. An upper must touch its own
//! observed separator; a valid standalone MicroPDF417 is not a substitute.

use super::component::{self, Layout, Mode};
use super::composite_payload::{self, Secondary};
use super::rows::DataBarLayout;
use crate::clock::perf_counter;
use crate::execution::MatrixImage;
use crate::pdf417::frontend::projected_pattern;

pub(super) struct Anchor<'a> {
    /// Maps primary module coordinates to the borrowed image. The top data
    /// row starts at y=0, at the left edge of its nominal guards.
    pub(super) map: &'a [f64; 9],
    pub(super) first_row: &'a [u8],
    pub(super) layout: DataBarLayout,
    pub(super) threshold: f64,
}

#[derive(Clone, Copy, Debug)]
pub(super) struct Upper {
    /// Left, top, right, bottom in the primary's logical coordinate system.
    pub(super) bounds: [f64; 4],
    pub(super) mode: Mode,
    rows: u8,
}

pub(super) enum Resolution {
    Absent,
    Ambiguous,
    Deadline,
    Located { upper: Upper, secondary: Option<Secondary> },
}

struct Alignment {
    columns: u8,
    x_a: f64,
    x_b: f64,
    separator_end: usize,
}

impl Alignment {
    /// Nominal centers from ISO 24723 §12.3; not point constraints. The
    /// fitted orientation, local pitch and separator gate the search window.
    fn new(anchor: &Anchor<'_>) -> Option<Self> {
        use DataBarLayout::*;
        let width = anchor.first_row.len();
        let value = match anchor.layout {
            OmnidirectionalOrTruncated if width == 96 => (4, -4., -4., 92),
            Stacked | StackedOmnidirectional | StackedUnspecified if width == 50 => (2, 1., 1., 46),
            Limited if width == 79 => (3, 1., -9., 70),
            Expanded | ExpandedStacked if width >= 102 => (4, 2., 2., width - 4),
            _ => return None,
        };
        Some(Self { columns: value.0, x_a: value.1, x_b: value.2, separator_end: value.3 })
    }
}

fn in_finder(layout: DataBarLayout, x: usize) -> bool {
    use DataBarLayout::*;
    match layout {
        Limited => false,
        Expanded | ExpandedStacked => x >= 19 && (x - 19) % 49 < 15,
        OmnidirectionalOrTruncated => (18..31).contains(&x) || (63..76).contains(&x),
        _ => (18..31).contains(&x),
    }
}

fn separator(image: MatrixImage<'_>, anchor: &Anchor<'_>, y: f64, end: usize) -> bool {
    let mut compared = 0;
    let mut missed = 0;
    let mut dark = 0;
    for (start, row) in anchor.first_row.chunks(17).enumerate() {
        let x = start * 17;
        let Some(marks) = projected_pattern(image, anchor.map, x as f64, y, row.len(), anchor.threshold) else {
            continue;
        };
        for (i, &under) in row.iter().enumerate() {
            let at = x + i;
            if in_finder(anchor.layout, at) || under > 1 {
                continue;
            }
            let observed = (marks >> (row.len() - i - 1)) as u8 & 1;
            let expected = if (4..end).contains(&at) { 1 - under } else { 0 };
            compared += 1;
            missed += usize::from(observed != expected);
            dark += usize::from(observed == 1);
        }
    }
    compared >= anchor.first_row.len() / 2 && dark >= 8 && 12 * missed <= compared
}

fn map_columns(source: &[f64; 9], left: f64, scale: f64) -> [f64; 9] {
    let mut result = *source;
    for i in [0, 3, 6] {
        result[i + 2] += result[i] * left;
        result[i] *= scale;
    }
    result
}

fn map_rows(source: &[f64; 9], slope: f64, centre: f64) -> [f64; 9] {
    let mut result = *source;
    for i in [0, 3, 6] {
        result[i] += result[i + 1] * slope;
        result[i + 2] -= result[i + 1] * slope * centre;
    }
    result
}

fn same_footprint(a: Upper, b: Upper) -> bool {
    a.rows == b.rows && a.mode == b.mode
        && (a.bounds[0] - b.bounds[0]).abs() < 2.
        && (a.bounds[2] - b.bounds[2]).abs() < 2.
        && (a.bounds[3] - b.bounds[3]).abs() < 1.
        && (a.bounds[1] - b.bounds[1]).abs() < 3.
}

fn evaluated(
    image: MatrixImage<'_>, anchor: &Anchor<'_>, placement: Upper, shape: Layout, scale: f64, slope: f64,
    decoder: Option<&mut component::Decoder>, deadline: f64,
) -> Option<Option<Secondary>> {
    let [left, top, _, bottom] = placement.bounds;
    let height = (bottom - top) / f64::from(shape.rows);
    let map = map_rows(&map_columns(anchor.map, left, scale), slope, 0.5 * shape.width() as f64);
    let mut sample = |row: usize, offset: usize, width: usize| {
        projected_pattern(image, &map, offset as f64, top + (row as f64 + 0.5) * height, width, anchor.threshold)
    };
    let last = usize::from(shape.rows - 1);
    if !component::rap_matches(shape, last, &mut sample) || !component::rap_matches(shape, 0, &mut sample) {
        return None;
    }
    let y = bottom - 0.5 * height;
    let width = shape.width() as f64;
    // Known, light support outside the tight body, not synthetic off-image
    // white pixels. This also rejects a close but horizontally separate label.
    // Test the same measured row in the corrected local pose.
    if projected_pattern(image, &map, -1., y, 1, anchor.threshold) != Some(0)
        || projected_pattern(image, &map, width, y, 1, anchor.threshold) != Some(0)
    {
        return None;
    }
    if let Some(owner) = decoder {
        let binary = owner.decode(shape, sample, deadline)?;
        let (bytes, bit_len) = binary.bits();
        return Some(Some(composite_payload::decode_component(bytes, bit_len, binary.escape, deadline)?));
    }
    let mut supported = 2;
    for i in 1..last {
        if perf_counter() >= deadline {
            return None;
        }
        supported += usize::from(component::rap_matches(shape, i, &mut sample));
    }
    (supported >= 3 && supported * 5 >= usize::from(shape.rows) * 4).then_some(None)
}

/// Resolve one bounded primary-relative window. A structurally fitted upper
/// can be returned without interpreting data when `decoder` is absent. Where
/// decoding is requested, only corrected and fully parsed bytes are retained.
pub(super) fn resolve(
    image: MatrixImage<'_>, anchor: &Anchor<'_>, mut decoder: Option<&mut component::Decoder>, deadline: f64,
) -> Resolution {
    let Some(alignment) = Alignment::new(anchor) else { return Resolution::Absent };
    if perf_counter() >= deadline {
        return Resolution::Deadline;
    }
    let mut first: Option<(Upper, Option<Secondary>)> = None;
    for gap in [1., 0.75, 1.25, 0.55, 1.5, 1.75] {
        if !separator(image, anchor, -0.5 * gap, alignment.separator_end) {
            continue;
        }
        for shape in component::layouts(alignment.columns) {
            let initial = if shape.mode == Mode::A { alignment.x_a } else { alignment.x_b };
            let width = shape.width() as f64;
            for scale in [1., 0.99, 1.01, 0.98, 1.02, 0.95, 1.05] {
                for shift in [0., -0.5, 0.5, -1., 1., -1.5, 1.5] {
                    let left = initial + shift + (1. - scale) * 0.5 * width;
                    let right = left + scale * width;
                    for height in [2., 1.95, 2.05, 1.9, 2.1, 1.8, 2.2, 1.7, 2.4, 1.6, 2.7, 3.] {
                        if perf_counter() >= deadline {
                            return Resolution::Deadline;
                        }
                        let bottom = -gap;
                        let top = bottom - f64::from(shape.rows) * height;
                        let upper = Upper { bounds: [left, top, right, bottom], mode: shape.mode, rows: shape.rows };
                        if first.as_ref().is_some_and(|(old, _)| same_footprint(*old, upper)) {
                            // Nearby geometrical samplings of the same accepted bank
                            // are not additional uppers or independent observations.
                            continue;
                        }
                        let accepted = [0., -0.006, 0.006].into_iter().find_map(|slope| {
                            evaluated(image, anchor, upper, shape, scale, slope, decoder.as_deref_mut(), deadline)
                        });
                        let Some(secondary) = accepted else { continue; };
                        if first.is_some() {
                            return Resolution::Ambiguous;
                        }
                        first = Some((upper, secondary));
                    }
                }
            }
        }
    }
    if perf_counter() >= deadline {
        Resolution::Deadline
    } else if let Some((upper, secondary)) = first {
        Resolution::Located { upper, secondary }
    } else {
        Resolution::Absent
    }
}

/// Find independent CC-A marks above a primary when a valid association is
/// absent. This is ownership evidence only: neither a wrong-width nor a
/// displaced bank may extend the DataBar envelope or publish a payload.
pub(super) fn unpaired_cc_a(image: MatrixImage<'_>, anchor: &Anchor<'_>, deadline: f64) -> Option<Upper> {
    let alignment = Alignment::new(anchor)?;
    let mut found = None;
    for gap in [1., 0.75, 1.25, 0.55, 1.5, 1.75] {
        if perf_counter() >= deadline { return None; }
        if !separator(image, anchor, -0.5 * gap, alignment.separator_end) { continue; }
        for height in [2., 1.95, 2.05, 1.9, 2.1, 1.8, 2.2, 1.7, 2.4] {
            let y = -gap - 0.5 * height;
            let mut first = f64::INFINITY;
            let mut last = f64::NEG_INFINITY;
            // 99 modules is the widest CC-A. Inspect both sides of the
            // nominal anchor, but do not cross into a remote body.
            for tick in -48..=456 {
                if tick % 32 == 0 && perf_counter() >= deadline { return None; }
                let x = alignment.x_a + f64::from(tick) * 0.25;
                if projected_pattern(image, anchor.map, x - 0.5, y, 1, anchor.threshold) == Some(1) {
                    first = first.min(x);
                    last = last.max(x);
                }
            }
            let span = last - first + 0.25;
            if !span.is_finite() { continue; }
            for shape in (2..=4).flat_map(component::layouts).filter(|s| s.mode == Mode::A) {
                let width = shape.width() as f64;
                let scale = span / width;
                if !(0.94..=1.06).contains(&scale) { continue; }
                for shift in [0., -0.25, 0.25] {
                    let left = first - 0.125 + shift;
                    let bottom = -gap;
                    let upper = Upper { bounds: [left, bottom - f64::from(shape.rows) * height,
                        left + span, bottom], mode: Mode::A, rows: shape.rows };
                    if found.is_some_and(|old| same_footprint(old, upper)) { continue; }
                    if evaluated(image, anchor, upper, shape, scale, 0., None, deadline).is_some() {
                        if found.is_some() { return None; }
                        found = Some(upper);
                    }
                }
            }
        }
    }
    found
}

/// The GS1 pre-defined lengths are a closed table of two-digit prefixes, not
/// a registry of every AI. All other elements require GS before another one.
pub(super) fn join_with_gs(mut primary: &[u8]) -> Option<bool> {
    while !primary.is_empty() {
        let [a, b, ..] = *primary else { return None };
        if !(a.is_ascii_digit() && b.is_ascii_digit()) {
            return None;
        }
        match (a - b'0') * 10 + b - b'0' {
            0 => primary = primary.get(20..)?,
            1..=3 | 41 => primary = primary.get(16..)?,
            4 => primary = primary.get(18..)?,
            11..=19 => primary = primary.get(8..)?,
            20 => primary = primary.get(4..)?,
            31..=36 => primary = primary.get(10..)?,
            _ => match primary.iter().position(|&byte| byte == 0x1d) {
                None => return (primary.len() >= 3).then_some(true),
                Some(end) if end >= 3 => primary = &primary[end + 1..],
                _ => return None,
            },
        }
    }
    Some(false)
}

#[cfg(test)]
mod tests;
