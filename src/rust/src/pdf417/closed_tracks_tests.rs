// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors.
//! Regression fixtures use real cardinal source runs to test lineage, retained observations, gaps, exact ties, interruption and bounded-storage exhaustion. A copied closure must contain actual observations rather than fitted endpoints.
use super::*;
use crate::image::BarryGray;
use std::collections::{BTreeMap, BTreeSet};

/// Borrow test pixels with explicit width, height and byte stride; no copy or padding synthesis is performed.
fn image(pixels: &[u8], width: usize, height: usize, stride: usize) -> MatrixImage<'_> {
    MatrixImage {
        pixels: BarryGray::new(pixels),
        width: width as i64,
        height: height as i64,
        stride: stride as i64,
    }
}

/// Drive resumable acquisition and collect observations for independent support/lifecycle assertions.
fn collect(search: &mut ClosedSearch, source: MatrixImage<'_>, interrupt: bool) -> Vec<ClosedStep> {
    // The row/fitter prefix is not part of the persistent acquisition tile.
    let mut workspace = [-1; 90 + 4096];
    let mut events = Vec::new();
    let limit = 8 * source.width as usize * source.height as usize + 10000;
    for _ in 0..limit {
        if interrupt {
            assert!(matches!(
                search.advance(source, &mut workspace[90..], f64::NEG_INFINITY, |_| true),
                ClosedStep::Deadline
            ));
        }
        let step = search.advance(source, &mut workspace[90..], f64::INFINITY, |_| true);
        workspace[..90].fill(-317);
        match step {
            ClosedStep::Closed(_) => events.push(step),
            ClosedStep::Progress => {}
            ClosedStep::Complete => return events,
            ClosedStep::Deadline => panic!("unlimited source search expired"),
            ClosedStep::WorkLimit => panic!("bounded fixture exhausted source storage"),
        }
    }
    panic!("source search did not complete");
}

/// Return the original cardinal observation axis, not the fitted physical normal axis.
fn axis(seed: &TrackedSeed) -> usize {
    usize::from(seed.observation.direction[1] != 0.)
}

/// Select test contacts by original axis, physical polarity and directed facing.
fn selected(seed: &TrackedSeed, wanted_axis: usize, inverted: bool, facing: f64) -> bool {
    axis(seed) == wanted_axis && seed.observation.inverted == inverted
        && seed.observation.direction[wanted_axis] == facing
}

/// Extract selected copied representative groups from closed-search events without changing their order.
fn closed(events: &[ClosedStep], wanted_axis: usize, inverted: bool, facing: f64) -> Vec<Vec<TrackedSeed>> {
    events.iter().filter_map(|event| match event {
        ClosedStep::Closed(seeds) => {
            let group: Vec<_> = seeds.iter().flatten().copied()
                .filter(|seed| selected(seed, wanted_axis, inverted, facing)).collect();
            if group.is_empty() { None } else { Some(group) }
        }
        _ => None,
    }).collect()
}

/// Check the physical unit normal and profile span against independently calculated source geometry.
fn assert_normal(seed: &TrackedSeed, expected: [f64; 2], span: f64) {
    let length = expected[0].hypot(expected[1]);
    assert!(seed.direction.into_iter().all(f64::is_finite));
    assert!((seed.direction[0] - expected[0] / length).abs() < 1e-12, "{seed:?}");
    assert!((seed.direction[1] - expected[1] / length).abs() < 1e-12, "{seed:?}");
    assert_eq!(seed.span, span);
    assert!(seed.direction[0] * seed.observation.direction[0]
        + seed.direction[1] * seed.observation.direction[1] > 0.);
    assert_ne!(seed.lineage, 0);
}

/// Require retained representatives to come from actual expected profiles and keep first/last coverage within the five-seed bound.
fn assert_observed_profiles(seeds: &[TrackedSeed], axis: usize, profiles: &[f64]) {
    let actual: Vec<_> = seeds.iter().map(|seed| seed.observation.point[1 - axis]).collect();
    assert!(actual.len() <= 5);
    assert_eq!(actual.first(), profiles.first());
    assert_eq!(actual.last(), profiles.last());
    assert!(actual.windows(2).all(|pair| pair[0] < pair[1]));
    assert!(actual.iter().all(|profile| profiles.contains(profile)));
    if profiles.len() >= 4 {
        let first = profiles[0];
        let span = profiles[profiles.len() - 1] - first;
        assert!(actual.iter().any(|profile|
            *profile >= first + span * 0.25 && *profile <= first + span * 0.75));
    }
}

/// Serialize observation floating-point bits and lineage for exact uninterrupted/interrupted comparison.
fn signature(events: &[ClosedStep]) -> Vec<Vec<([u64; 9], u32, bool)>> {
    /// Encode actual observation and support bits for deterministic lifecycle comparisons.
    fn seed_key(seed: &TrackedSeed) -> ([u64; 9], u32, bool) {
        let raw = seed.observation;
        ([raw.point[0].to_bits(), raw.point[1].to_bits(), raw.direction[0].to_bits(),
            raw.direction[1].to_bits(), raw.width.to_bits(), raw.threshold.to_bits(),
            seed.direction[0].to_bits(), seed.direction[1].to_bits(), seed.span.to_bits()],
            seed.lineage, raw.inverted)
    }
    events.iter().map(|event| match event {
        ClosedStep::Closed(seeds) => seeds.iter().flatten().map(seed_key).collect(),
        _ => panic!("not a source event"),
    }).collect()
}

/// Render supplied bounded run intervals on three-pixel original profiles without using production acquisition logic.
fn profile_source(width: usize, profiles: &[&[(usize, usize)]]) -> Vec<u8> {
    let mut pixels = vec![240; width * profiles.len() * 3];
    for (profile, runs) in profiles.iter().enumerate() {
        for y in profile * 3..profile * 3 + 3 {
            for &(start, end) in *runs {
                pixels[y * width + start..y * width + end].fill(16);
            }
        }
    }
    pixels
}

/// Regression: actual contacts keep both axes physical polarities and facing.
#[test]
fn actual_contacts_keep_both_axes_physical_polarities_and_facing() {
    for inverted in [false, true] {
        for transpose in [false, true] {
            let (width, height) = if transpose { (16, 24) } else { (24, 16) };
            let background = if inverted { 16 } else { 240 };
            let foreground = 256 - background;
            let mut pixels = vec![background as u8; width * height];
            for y in 0..height {
                for x in 0..width {
                    let along = if transpose { y } else { x };
                    if (8..12).contains(&along) {
                        pixels[y * width + x] = foreground as u8;
                    }
                }
            }
            let events = collect(&mut ClosedSearch::new(), image(&pixels, width, height, width), false);
            let wanted_axis = usize::from(transpose);
            let mut lineages = BTreeSet::new();
            for facing in [1., -1.] {
                let groups = closed(&events, wanted_axis, inverted, facing);
                assert_eq!(groups.len(), 1);
                assert_eq!(groups[0].len(), 4);
                let along = if facing > 0. { 8. } else { 12. };
                assert_observed_profiles(&groups[0], wanted_axis, &[0.5, 3.5, 6.5, 9.5, 12.5, 15.5]);
                for seed in &groups[0] {
                    assert_eq!(seed.observation.point[wanted_axis], along);
                    assert_eq!(seed.observation.width, 4.);
                    assert_eq!(seed.observation.threshold, 128.);
                    assert_normal(seed, if transpose { [0., facing] } else { [facing, 0.] }, 15.);
                    assert_eq!(seed.lineage, groups[0][0].lineage);
                }
                assert!(lineages.insert(groups[0][0].lineage));
            }
        }
    }
}

/// Regression: diagonal source support uses real points not cardinal or synthetic endpoints.
#[test]
fn diagonal_source_support_uses_real_points_not_cardinal_or_synthetic_endpoints() {
    let (width, height) = (48, 16);
    let mut pixels = vec![240; width * height];
    for y in 0..height {
        pixels[y * width + 8 + y..y * width + 12 + y].fill(16);
    }
    let events = collect(&mut ClosedSearch::new(), image(&pixels, width, height, width), false);
    for facing in [1., -1.] {
        let groups = closed(&events, 0, false, facing);
        assert_eq!(groups.len(), 1);
        let base = if facing > 0. { 8. } else { 12. };
        assert_observed_profiles(&groups[0], 0, &[0.5, 3.5, 6.5, 9.5, 12.5, 15.5]);
        for seed in &groups[0] {
            let y = seed.observation.point[1] - 0.5;
            assert_eq!(seed.observation.point[0], base + y);
            assert_normal(seed, [facing, -facing], 15.);
        }
    }
}

/// Regression: every retained observation keeps its own source threshold and width.
#[test]
fn every_retained_observation_keeps_its_own_source_threshold_and_width() {
    let levels = [(10, 13), (10, 12), (16, 241), (21, 250), (32, 239), (41, 220)];
    let (width, height) = (32, 18);
    let mut pixels = vec![0; width * height];
    for y in 0..height {
        let (low, high) = levels[y / 3];
        pixels[y * width..(y + 1) * width].fill(high);
        pixels[y * width + 8..y * width + 12 + y / 3].fill(low);
    }
    let events = collect(&mut ClosedSearch::new(), image(&pixels, width, height, width), false);
    let groups = closed(&events, 0, false, 1.);
    assert_eq!(groups.len(), 1);
    assert_observed_profiles(&groups[0], 0, &[0.5, 3.5, 6.5, 9.5, 12.5, 15.5]);
    for seed in &groups[0] {
        let profile = (seed.observation.point[1] as usize) / 3;
        let (low, high) = levels[profile];
        assert_eq!(seed.observation.point, [8., (profile * 3) as f64 + 0.5]);
        assert_eq!(seed.observation.threshold, (f64::from(low) + f64::from(high)) * 0.5);
        assert_eq!(seed.observation.width, (4 + profile) as f64);
    }
}

/// Regression: single profile closes at end without claiming support.
#[test]
fn single_profile_closes_at_end_without_claiming_support() {
    let mut pixels = vec![240; 20];
    pixels[6..10].fill(16);
    let source = image(&pixels, 20, 1, 20);
    let mut search = ClosedSearch::new();
    let events = collect(&mut search, source, true);
    assert!(events.iter().all(|event| matches!(event, ClosedStep::Closed(_))));
    assert_eq!(events.len(), 2);
    for facing in [1., -1.] {
        let groups = closed(&events, 0, false, facing);
        assert_eq!(groups.len(), 1);
        assert_eq!(groups[0].len(), 1);
        let seed = groups[0][0];
        assert_eq!(seed.observation.point, [if facing > 0. { 6. } else { 10. }, 0.5]);
        assert_eq!(seed.direction, [facing, 0.]);
        assert_eq!(seed.span, 0.);
        assert_ne!(seed.lineage, 0);
    }
    let mut scratch = [-1; 4096];
    assert!(matches!(search.advance(source, &mut scratch, f64::INFINITY, |_| true), ClosedStep::Complete));
    assert!(matches!(search.advance(source, &mut scratch, f64::NEG_INFINITY, |_| true), ClosedStep::Deadline));
}

/// Regression: two and three contact closures keep each actual observation once.
#[test]
fn two_and_three_contact_closures_keep_each_actual_observation_once() {
    for count in [2, 3] {
        let runs: &[ (usize, usize) ] = &[(8, 12)];
        let profiles = vec![runs; count];
        let pixels = profile_source(24, &profiles);
        let events = collect(&mut ClosedSearch::new(), image(&pixels, 24, count * 3, 24), false);
        let groups = closed(&events, 0, false, 1.);
        assert_eq!(groups.len(), 1);
        assert_eq!(groups[0].len(), count);
        let actual: Vec<_> = groups[0].iter().map(|seed| seed.observation.point).collect();
        let expected: Vec<_> = (0..count).map(|profile| [8., (3 * profile) as f64 + 0.5]).collect();
        assert_eq!(actual, expected);
    }
}

/// Regression: one missing profile joins but two missing profiles close distinct bodies.
#[test]
fn one_missing_profile_joins_but_two_missing_profiles_close_distinct_bodies() {
    let pixels = profile_source(24, &[&[(8, 12)], &[], &[(8, 12)], &[], &[], &[(8, 12)], &[(8, 12)]]);
    let events = collect(&mut ClosedSearch::new(), image(&pixels, 24, 21, 24), true);
    for facing in [1., -1.] {
        let groups = closed(&events, 0, false, facing);
        assert_eq!(groups.len(), 2);
        let profiles: Vec<Vec<_>> = groups.iter().map(|group| group.iter()
            .map(|seed| seed.observation.point[1]).collect()).collect();
        assert_eq!(profiles, vec![vec![0.5, 6.5], vec![15.5, 18.5]]);
        assert_ne!(groups[0][0].lineage, groups[1][0].lineage);
        assert!(groups[0].iter().all(|seed| seed.span == 6.));
        assert!(groups[1].iter().all(|seed| seed.span == 3.));
    }
}

/// Regression: an empty profile gap flushes before later axis evidence.
#[test]
fn an_empty_profile_gap_flushes_before_later_axis_evidence() {
    let (width, height) = (13, 10);
    let mut pixels = vec![255; width * height];
    for y in 2..6 { pixels[y * width + 3..y * width + 7].fill(0); }
    let events = collect(&mut ClosedSearch::new(), image(&pixels, width, height, width), true);
    let mut reached_columns = false;
    let mut row_groups = 0;
    for event in &events {
        let seeds: Vec<_> = match event {
            ClosedStep::Closed(group) => group.iter().flatten().copied().collect(),
            _ => unreachable!(),
        };
        if axis(&seeds[0]) == 1 { reached_columns = true; }
        else {
            assert!(!reached_columns, "old-axis closure arrived after new-axis admission");
            row_groups += 1;
            assert_eq!(seeds.len(), 1);
            assert_eq!(seeds[0].span, 0.);
        }
    }
    assert_eq!(row_groups, 2);
    assert!(reached_columns);
    for facing in [1., -1.] {
        let groups = closed(&events, 1, false, facing);
        assert_eq!(groups.len(), 1);
        assert_eq!(groups[0].len(), 2);
    }
}

/// Regression: nearby parallel bodies keep independent source lineages.
#[test]
fn nearby_parallel_bodies_keep_independent_source_lineages() {
    let profile: &[(usize, usize)] = &[(8, 10), (12, 14)];
    let profiles: &[&[(usize, usize)]] = &[profile; 7];
    let pixels = profile_source(24, profiles);
    let events = collect(&mut ClosedSearch::new(), image(&pixels, 24, 21, 24), true);
    let groups = closed(&events, 0, false, 1.);
    assert_eq!(groups.len(), 2);
    let mut alongs = BTreeSet::new();
    let mut lineages = BTreeSet::new();
    for group in &groups {
        assert_eq!(group.len(), 4);
        let along = group[0].observation.point[0];
        assert!(alongs.insert(along as u16));
        assert!(lineages.insert(group[0].lineage));
        for seed in group {
            assert_eq!(seed.observation.point[0], along);
            assert_eq!(seed.lineage, group[0].lineage);
            assert_normal(seed, [1., 0.], 18.);
        }
    }
    assert_eq!(alongs, BTreeSet::from([8, 12]));
}

/// Regression: exact prediction ties split rather than merge independent edges.
#[test]
fn exact_prediction_ties_split_rather_than_merge_independent_edges() {
    let pixels = profile_source(24, &[&[(8, 10), (12, 14)], &[(10, 12)], &[(10, 12)]]);
    let events = collect(&mut ClosedSearch::new(), image(&pixels, 24, 9, 24), false);
    let groups = closed(&events, 0, false, 1.);
    assert_eq!(groups.len(), 3);
    let mut actual: Vec<Vec<_>> = groups.iter().map(|group| group.iter()
        .map(|seed| [seed.observation.point[0] as u16, seed.observation.point[1] as u16]).collect()).collect();
    actual.sort();
    assert_eq!(actual, vec![vec![[8, 0]], vec![[10, 3], [10, 6]], vec![[12, 0]]]);
    assert_eq!(groups.iter().map(|group| group[0].lineage).collect::<BTreeSet<_>>().len(), 3);
}

/// Regression: a history edge can support only one contact in the next profile.
#[test]
fn a_history_edge_can_support_only_one_contact_in_the_next_profile() {
    let pixels = profile_source(28, &[&[(8, 16)], &[(8, 10), (12, 14)]]);
    let events = collect(&mut ClosedSearch::new(), image(&pixels, 28, 6, 28), true);
    let groups = closed(&events, 0, false, 1.);
    assert_eq!(groups.len(), 2);
    let continuing = groups.iter().find(|group| group[0].observation.point[0] == 8.).unwrap();
    let independent = groups.iter().find(|group| group[0].observation.point[0] == 12.).unwrap();
    assert_eq!(continuing.len(), 2);
    assert_eq!(independent.len(), 1);
    assert_eq!(independent[0].span, 0.);
    assert_ne!(continuing[0].lineage, independent[0].lineage);
}

/// Regression: established source prediction keeps close diagonal tracks separate.
#[test]
fn established_source_prediction_keeps_close_diagonal_tracks_separate() {
    let pixels = profile_source(32, &[
        &[(8, 10), (12, 14)], &[(9, 11), (13, 15)],
        &[(10, 12), (14, 16)], &[(11, 13), (15, 17)], &[(12, 14), (16, 18)],
    ]);
    let events = collect(&mut ClosedSearch::new(), image(&pixels, 32, 15, 32), false);
    let groups = closed(&events, 0, false, 1.);
    assert_eq!(groups.len(), 2);
    let mut sources = BTreeSet::new();
    for group in groups {
        assert_observed_profiles(&group, 0, &[0.5, 3.5, 6.5, 9.5, 12.5]);
        let start = group[0].observation.point[0];
        assert!(sources.insert(start as u16));
        for seed in group {
            let profile = (seed.observation.point[1] as usize) / 3;
            assert_eq!(seed.observation.point[0], start + profile as f64);
            assert_normal(&seed, [3., -1.], 12.);
        }
    }
    assert_eq!(sources, BTreeSet::from([8, 12]));
}

/// Regression: original interval and entering edge windows are both required.
#[test]
fn original_interval_and_entering_edge_windows_are_both_required() {
    let cases: &[(&[&[(usize, usize)]], usize)] = &[
        (&[&[(10, 12)], &[(14, 16)]], 1), // delta+1 and two-pixel interval gap, inclusive.
        (&[&[(10, 30)], &[(15, 35)]], 2), // Overlap alone cannot admit a five-pixel jump.
        (&[&[(10, 12)], &[], &[(14, 16)]], 1),
        (&[&[(10, 12)], &[], &[(15, 17)]], 2), // delta+1 passes, interval gap does not.
    ];
    for &(profiles, expected) in cases {
        let pixels = profile_source(48, profiles);
        let events = collect(&mut ClosedSearch::new(), image(&pixels, 48, profiles.len() * 3, 48), false);
        let groups = closed(&events, 0, false, 1.);
        assert_eq!(groups.len(), expected, "profiles={profiles:?}");
        if expected == 1 { assert_eq!(groups[0].len(), 2); }
        else { assert!(groups.iter().all(|group| group.len() == 1 && group[0].span == 0.)); }
    }
}

/// Regression: expiry preserves pending contacts and closed queues.
#[test]
fn expiry_preserves_pending_contacts_and_closed_queues() {
    let pixels = profile_source(40, &[
        &[(8, 10), (12, 14)], &[(8, 10), (12, 14)], &[], &[],
        &[(9, 13)], &[(10, 14)], &[(11, 15)], &[], &[],
    ]);
    let source = image(&pixels, 40, 27, 40);
    let expected = collect(&mut ClosedSearch::new(), source, false);
    let actual = collect(&mut ClosedSearch::new(), source, true);
    assert_eq!(signature(&actual), signature(&expected));
    let mut seen = BTreeMap::new();
    for event in actual {
        if let ClosedStep::Closed(group) = event {
            let seeds: Vec<_> = group.into_iter().flatten().collect();
            assert!(!seeds.is_empty());
            let lineage = seeds[0].lineage;
            assert!(seeds.iter().all(|seed| seed.lineage == lineage));
            assert!(seen.insert(lineage, ()).is_none(), "one edge closed more than once");
        }
    }
}

/// Regression: minimal final stride row has no padding evidence or fabricated support.
#[test]
fn minimal_final_stride_row_has_no_padding_evidence_or_fabricated_support() {
    let (width, height, stride) = (10, 7, 17);
    let mut pixels = vec![0; (height - 1) * stride + width];
    for y in 0..height { pixels[y * stride..y * stride + width].fill(255); }
    for y in 2..5 { pixels[y * stride + 3..y * stride + 6].fill(0); }
    let events = collect(&mut ClosedSearch::new(), image(&pixels, width, height, stride), true);
    assert_eq!(events.len(), 4);
    let mut actual = BTreeSet::new();
    for event in events {
        let ClosedStep::Closed(group) = event else { panic!("single-profile body claimed support"); };
        let seeds: Vec<_> = group.into_iter().flatten().collect();
        assert_eq!(seeds.len(), 1);
        let seed = seeds[0];
        assert_eq!(seed.span, 0.);
        assert_eq!(seed.direction, seed.observation.direction);
        assert_eq!(seed.observation.width, 3.);
        assert_eq!(seed.observation.threshold, 127.5);
        actual.insert(seed.observation.point.map(f64::to_bits));
    }
    assert_eq!(actual, BTreeSet::from([
        [3_f64.to_bits(), 3.5_f64.to_bits()], [6_f64.to_bits(), 3.5_f64.to_bits()],
        [3.5_f64.to_bits(), 2_f64.to_bits()], [3.5_f64.to_bits(), 5_f64.to_bits()],
    ]));
}

/// Regression: acquisition tiles and fitter prefix survive many source and queue yields.
#[test]
fn acquisition_tiles_and_fitter_prefix_survive_many_source_and_queue_yields() {
    let (width, height) = (12325, 10);
    let mut pixels = vec![255; width * height];
    for y in 0..height { pixels[y * width + 4093..y * width + 4101].fill(0); }
    let source = image(&pixels, width, height, width);
    let expected = collect(&mut ClosedSearch::new(), source, false);
    let actual = collect(&mut ClosedSearch::new(), source, true);
    assert_eq!(signature(&actual), signature(&expected));
    for facing in [1., -1.] {
        let groups = closed(&actual, 0, false, facing);
        assert_eq!(groups.len(), 1);
        assert_observed_profiles(&groups[0], 0, &[0.5, 3.5, 6.5, 9.5]);
        for seed in &groups[0] {
            assert_eq!(seed.observation.point[0], if facing > 0. { 4093. } else { 4101. });
            assert_eq!(seed.observation.threshold, 127.5);
            assert_eq!(seed.observation.width, 8.);
        }
    }
}

/// Regression: dense single profile retains every independent closed run.
#[test]
fn dense_single_profile_retains_every_independent_closed_run() {
    let width = 8000;
    let pixels: Vec<_> = (0..width).map(|x| if (x / 2) % 2 == 0 { 255 } else { 0 }).collect();
    let events = collect(&mut ClosedSearch::new(), image(&pixels, width, 1, width), true);
    // All 3998 interior two-pixel runs have two physically distinct contacts;
    // neither boundary run has both contacts and neither may be invented.
    assert_eq!(events.len(), 2 * (width / 2 - 2));
    let mut actual = BTreeSet::new();
    let mut lineages = BTreeSet::new();
    for event in events {
        let ClosedStep::Closed(group) = event else { panic!("one profile claimed support"); };
        let seeds: Vec<_> = group.into_iter().flatten().collect();
        assert_eq!(seeds.len(), 1);
        let seed = seeds[0];
        assert_eq!(seed.span, 0.);
        assert_eq!(seed.observation.width, 2.);
        assert!(actual.insert((seed.observation.point[0] as usize,
            seed.observation.direction[0].to_bits(), seed.observation.inverted)));
        assert!(lineages.insert(seed.lineage));
    }
    let expected: BTreeSet<_> = (1..width / 2 - 1).flat_map(|run| [
        (run * 2, 1_f64.to_bits(), run % 2 == 0),
        (run * 2 + 2, (-1_f64).to_bits(), run % 2 == 0),
    ]).collect();
    assert_eq!(actual, expected);
}

/// Regression: genuine capacity is work limit not false complete and deadline wins.
#[test]
fn genuine_capacity_is_work_limit_not_false_complete_and_deadline_wins() {
    let width = 65535;
    let pixels: Vec<_> = (0..width).map(|x| if (x / 2) % 2 == 0 { 255 } else { 0 }).collect();
    let source = image(&pixels, width, 1, width);
    let mut search = ClosedSearch::new();
    let mut scratch = [-1; 4096];
    let mut reached_limit = false;
    for _ in 0..width * 4 {
        match search.advance(source, &mut scratch, f64::INFINITY, |_| true) {
            ClosedStep::Progress => {}
            ClosedStep::WorkLimit => { reached_limit = true; break; }
            ClosedStep::Complete => panic!("dense unfinished source claimed completion"),
            ClosedStep::Deadline => panic!("unlimited acquisition expired"),
            _ => panic!("unfinished single profile published a fabricated closure/support"),
        }
    }
    assert!(reached_limit);
    assert!(matches!(search.advance(source, &mut scratch, f64::NEG_INFINITY, |_| true), ClosedStep::Deadline));
    assert!(matches!(search.advance(source, &mut scratch, f64::INFINITY, |_| true), ClosedStep::WorkLimit));
    search.reset();
    let short = [255, 255, 0, 0, 255, 255];
    let events = collect(&mut search, image(&short, 6, 1, 6), true);
    assert_eq!(events.len(), 2);
}

/// Regression: retired storage recycles without reusing lineages or dropping later bodies.
#[test]
fn retired_storage_recycles_without_reusing_lineages_or_dropping_later_bodies() {
    let (width, height) = (1000, 420);
    let mut pixels = vec![255; width * height];
    for y in 0..height {
        if y % 12 < 6 {
            for x in 0..width {
                if (x / 2) % 2 != 0 { pixels[y * width + x] = 0; }
            }
        }
    }
    let events = collect(&mut ClosedSearch::new(), image(&pixels, width, height, width), false);
    let groups = closed(&events, 0, false, 1.);
    // 250 dark runs minus the right boundary run, at 35 independent bands.
    assert_eq!(groups.len(), 249 * 35);
    let mut lineages = BTreeSet::new();
    for group in groups {
        assert_eq!(group.len(), 2);
        assert_eq!(group[1].observation.point[1] - group[0].observation.point[1], 3.);
        assert!(lineages.insert(group[0].lineage));
        assert_eq!(group[0].lineage, group[1].lineage);
    }
}

/// Regression: reset clears pending and closed history after large short and expired calls.
#[test]
fn reset_clears_pending_and_closed_history_after_large_short_and_expired_calls() {
    let profile: &[(usize, usize)] = &[(8, 12)];
    let long = profile_source(40, &[profile; 9]);
    let long_source = image(&long, 40, 27, 40);
    let mut search = ClosedSearch::new();
    let mut scratch = [-1; 4096];
    loop {
        match search.advance(long_source, &mut scratch, f64::INFINITY, |_| true) {
            ClosedStep::Closed(_) => break,
            ClosedStep::Progress => {}
            _ => panic!("supported long edge never closed"),
        }
    }
    // Stage the other actual closure, then expire before its delivery. Reset
    // must discard the copied group as well as the remaining profile history.
    while search.ready.is_none() {
        assert!(search.retire_one(search.search.location()));
    }
    assert!(matches!(search.advance(long_source, &mut scratch, f64::NEG_INFINITY, |_| true), ClosedStep::Deadline));
    assert!(search.ready.is_some());
    search.reset();
    let short = [13, 13, 10, 11, 11, 12, 13, 13];
    let source = image(&short, 8, 1, 8);
    assert!(matches!(search.advance(source, &mut scratch, f64::NEG_INFINITY, |_| true), ClosedStep::Deadline));
    let expected = collect(&mut ClosedSearch::new(), source, false);
    let actual = collect(&mut search, source, true);
    assert_eq!(signature(&actual), signature(&expected));
    search.reset();
    let repeated = collect(&mut search, long_source, true);
    let fresh = collect(&mut ClosedSearch::new(), long_source, false);
    assert_eq!(signature(&repeated), signature(&fresh));
}

/// Regression: opposite physical polarities at the same source edge never share support.
#[test]
fn opposite_physical_polarities_at_the_same_source_edge_never_share_support() {
    let (width, height) = (24, 6);
    let mut pixels = vec![0; width * height];
    for y in 0..height {
        let (background, foreground) = if y < 3 { (240, 16) } else { (16, 240) };
        pixels[y * width..(y + 1) * width].fill(background);
        pixels[y * width + 8..y * width + 12].fill(foreground);
    }
    let events = collect(&mut ClosedSearch::new(), image(&pixels, width, height, width), true);
    let mut lineages = BTreeSet::new();
    for inverted in [false, true] {
        for facing in [1., -1.] {
            let groups = closed(&events, 0, inverted, facing);
            assert_eq!(groups.len(), 1);
            assert_eq!(groups[0].len(), 1);
            let seed = groups[0][0];
            assert_eq!(seed.observation.point[1], if inverted { 3.5 } else { 0.5 });
            assert_eq!(seed.direction, [facing, 0.]);
            assert_eq!(seed.span, 0.);
            assert!(lineages.insert(seed.lineage));
        }
    }
}

/// Regression: a consumed new axis contact survives all old axis closures and expiry.
#[test]
fn a_consumed_new_axis_contact_survives_all_old_axis_closures_and_expiry() {
    let (width, height) = (12, 10);
    let mut pixels = vec![255; width * height];
    for y in 2..6 { pixels[y * width..y * width + 2].fill(0); }
    // Closing at the penultimate pixel leaves acquisition at the profile end.
    // Its next call enters column zero and consumes a new-axis raw contact
    // before the caller can retire the final row's contacts.
    pixels[9 * width + 8..9 * width + 11].fill(0);
    let events = collect(&mut ClosedSearch::new(), image(&pixels, width, height, width), true);
    assert_eq!(events.len(), 4);
    let mut actual = Vec::new();
    for event in events {
        let ClosedStep::Closed(group) = event else { panic!("single contacts claimed support"); };
        let seeds: Vec<_> = group.into_iter().flatten().collect();
        assert_eq!(seeds.len(), 1);
        assert_eq!(seeds[0].span, 0.);
        actual.push((axis(&seeds[0]), seeds[0].observation.point));
    }
    assert_eq!(actual, vec![
        (0, [8., 9.5]), (0, [11., 9.5]),
        (1, [0.5, 2.]), (1, [0.5, 6.]),
    ]);
}

/// Regression: retained multi profile capacity preserves actual contacts and pending source.
#[test]
fn retained_multi_profile_capacity_preserves_actual_contacts_and_pending_source() {
    let (width, height) = (16404, 18);
    let mut pixels = vec![255; width * height];
    for y in 0..height {
        // Two distant bodies alternate at the original three-pixel profiles.
        // Each has coherent six-pixel continuation; neither may close or merge.
        let offset = if (y / 3) % 2 == 0 { 0 } else { 8208 };
        for x in 0..8192 {
            if (x / 2) % 2 != 0 { pixels[y * width + offset + x] = 0; }
        }
    }
    let source = image(&pixels, width, height, width);
    let mut search = ClosedSearch::new();
    let mut scratch = [-1; 4096];
    let mut limited = false;
    for _ in 0..width * height * 4 {
        match search.advance(source, &mut scratch, f64::INFINITY, |_| true) {
            ClosedStep::Progress => {}
            ClosedStep::WorkLimit => { limited = true; break; }
            ClosedStep::Closed(_) => panic!("coherent unfinished source was prematurely retired"),
            ClosedStep::Complete => panic!("over-capacity retained source claimed completion"),
            ClosedStep::Deadline => panic!("unlimited source expired"),
        }
    }
    assert!(limited);
    assert_eq!(search.contact_high, CONTACT_CAPACITY);
    assert_eq!(search.contact_free, NONE);
    // Each alternating band has 4,095 fully bounded runs. Both bodies have
    // supplied actual continuations, but their combined retention exceeds the
    // persistent-edge capacity before either body is eligible for closure.
    let mut lineages = BTreeSet::new();
    let mut actual = BTreeSet::new();
    for track in search.tracks.iter().filter(|track| track.lineage != 0) {
        assert!(lineages.insert(track.lineage));
        assert_eq!(track.axis, 0);
        let first = track.first.observation(track.axis);
        let first_profile = if first.point[0] < 8208. { 0.5 } else { 3.5 };
        assert_eq!(first.point[1], first_profile);
        assert!((1..=2).contains(&track.len));
        assert!(actual.insert((first.point[0] as usize, first.direction[0].to_bits(), first.inverted)));
        for index in 0..=usize::from(track.len) {
            let observation = track.retained(index, &search.contacts).observation(track.axis);
            assert_eq!(observation.point, [first.point[0], first_profile + 6. * index as f64]);
            assert_eq!(observation.direction, first.direction);
            assert_eq!(observation.inverted, first.inverted);
            assert_eq!(observation.width, 2.);
            assert_eq!(observation.threshold, 127.5);
        }
    }
    let expected: BTreeSet<_> = [0, 8208].into_iter().flat_map(|offset|
        (1..4096).flat_map(move |run| [
            (offset + run * 2, 1_f64.to_bits(), run % 2 == 0),
            (offset + run * 2 + 2, (-1_f64).to_bits(), run % 2 == 0),
        ])).collect();
    assert_eq!(actual, expected);
    assert_eq!(lineages.len(), 2 * 2 * 4095);
    let pending = search.pending.expect("capacity must retain the consumed source contact");
    let observation = pending.contact.observation(pending.axis);
    assert_eq!(pending.axis, 0);
    assert!(expected.contains(&(observation.point[0] as usize,
        observation.direction[0].to_bits(), observation.inverted)));
    assert!([0.5, 3.5, 6.5, 9.5, 12.5, 15.5].contains(&observation.point[1]));
    assert_eq!(observation.width, 2.);
    assert_eq!(observation.threshold, 127.5);
    assert!(matches!(search.advance(source, &mut scratch, f64::NEG_INFINITY, |_| true), ClosedStep::Deadline));
    assert!(matches!(search.advance(source, &mut scratch, f64::INFINITY, |_| true), ClosedStep::WorkLimit));
}

/// Regression: dense persistent profiles complete with distinct actual source coverage.
#[test]
fn dense_persistent_profiles_complete_with_distinct_actual_source_coverage() {
    assert_dense_persistent_profiles(8192);
    assert_dense_persistent_profiles(8196);
}

/// Exercise sustained dense profiles around the capacity boundary and require distinct actual source coverage without false completion.
fn assert_dense_persistent_profiles(width: usize) {
    let height = 13;
    let mut pixels = vec![255; width * height];
    for y in 0..height {
        for x in 0..width {
            if (x / 2) % 2 != 0 { pixels[y * width + x] = 0; }
        }
    }
    let source = image(&pixels, width, height, width);
    let mut search = ClosedSearch::new();
    let events = collect(&mut search, source, true);
    let storage_bytes = search.contacts.len() * std::mem::size_of::<Contact>()
        + search.tracks.len() * std::mem::size_of::<Track>()
        + search.banks.iter().map(|bank|
            bank.entries.len() * std::mem::size_of::<Entry>()).sum::<usize>();
    assert_eq!(storage_bytes, 1200 * 1024);
    let mut closures = BTreeMap::<u32, Vec<TrackedSeed>>::new();
    for event in events {
        match event {
            ClosedStep::Closed(group) => {
                let seeds: Vec<_> = group.into_iter().flatten().collect();
                assert_eq!(seeds.len(), 4);
                assert!(closures.insert(seeds[0].lineage, seeds).is_none());
            }
            _ => unreachable!(),
        }
    }
    // Every independent directed contact persists across five profiles;
    // no boundary run is promoted to an observed closed run.
    let expected_count = 2 * (width / 2 - 2);
    assert_eq!(closures.len(), expected_count);
    let mut actual = BTreeSet::new();
    for (lineage, seeds) in closures {
        assert_ne!(lineage, 0);
        let first = seeds[0].observation;
        let facing = first.direction[0];
        assert!(actual.insert((first.point[0] as usize, facing.to_bits(), first.inverted)));
        assert_observed_profiles(&seeds, 0, &[0.5, 3.5, 6.5, 9.5, 12.5]);
        for seed in &seeds {
            assert_eq!(seed.lineage, lineage);
            assert_eq!(axis(seed), 0);
            assert_eq!(seed.observation.point[0], first.point[0]);
            assert_eq!(seed.observation.direction, first.direction);
            assert_eq!(seed.observation.inverted, first.inverted);
            assert_eq!(seed.observation.threshold, 127.5);
            assert_eq!(seed.observation.width, 2.);
            assert_normal(seed, [facing, 0.], 12.);
        }
    }
    let expected: BTreeSet<_> = (1..width / 2 - 1).flat_map(|run| [
        (run * 2, 1_f64.to_bits(), run % 2 == 0),
        (run * 2 + 2, (-1_f64).to_bits(), run % 2 == 0),
    ]).collect();
    assert_eq!(actual, expected);
}
