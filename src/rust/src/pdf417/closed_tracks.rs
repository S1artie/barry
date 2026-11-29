// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors.
//! Association requires physical polarity/facing, interval continuity and entering-edge continuity. Exact prediction ties split lineages; stale history cannot consume a track twice. Deadline and work-limit outcomes preserve pending source evidence.
//! Bounded streaming coalescing of the unchanged cardinal source contacts.
//!
//! A bank is an immutable, along-sorted index of one observed profile. A live
//! track occurs in several banks, but only its latest occurrence can match or
//! close it. Updating that latest profile consumes the track for this profile:
//! neither a second current contact nor a second history bank can merge it.
//! Only first/last source coordinates predict continuation; no symbol evidence
//! or fitter state participates here.
//!
//! Reusable heap buffers hold 24,576 ten-byte tail observations, 24,576
//! thirty-six-byte track descriptors, and three 8,192-entry four-byte profile
//! indexes: 1200 KiB. Each track retains its first two observations inline and
//! two dyadic checkpoints plus the latest in the pool: 8,192 persistent edges.
//! One consumed contact and one ready closed group (up to five seeds) are
//! scalar owner state. Exhaustion retains that consumed contact and reports
//! WorkLimit, never Complete. Allocation occurs only in new(), via heap-built
//! slices; reset only discards reachability and calls never retain an image.
use super::search::{BarSearch, BarSeed, SearchStep, TrackedSeed};
use crate::execution::MatrixImage;
use std::cmp::Ordering;

const PROFILE_CAPACITY: usize = 8192;
const CONTACT_CAPACITY: usize = 3 * PROFILE_CAPACITY;
/// Maximum copied real observations per closure: first, second, dyadic checkpoints and latest (five slots).
pub(super) const REPRESENTATIVES: usize = 5;
const UNITS: usize = 64;
const NONE: u16 = u16::MAX;
const INVERTED: u8 = 1;
const NEGATIVE: u8 = 2;

// Ten bytes, retaining the actual half-integer threshold and integer source
// coordinates. Free contacts use `along` as their intrusive free-list link.
#[derive(Clone, Copy, PartialEq, Eq)]
struct Contact {
    along: u16,
    width: u16,
    profile: u16,
    cutoff: u16,
    flags: u8,
}

impl Contact {
    const EMPTY: Self = Self {
        along: 0,
        width: 0,
        profile: 0,
        cutoff: 0,
        flags: 0,
    };

    /// Pack an original cardinal contact into bounded integer coordinates and a doubled threshold without fitting it.
    fn from_seed(seed: BarSeed, axis: u8) -> Self {
        let axis = usize::from(axis);
        Self {
            along: seed.point[axis] as u16,
            width: seed.width as u16,
            profile: seed.point[1 - axis] as u16,
            cutoff: (seed.threshold * 2.) as u16,
            flags: if seed.inverted { INVERTED } else { 0 }
                | if seed.direction[axis] < 0. { NEGATIVE } else { 0 },
        }
    }

    /// Reconstruct the original cardinal contact, restoring its pixel-centred profile and half-integer threshold.
    fn observation(self, axis: u8) -> BarSeed {
        let along = f64::from(self.along);
        let across = f64::from(self.profile) + 0.5;
        let facing = if self.flags & NEGATIVE != 0 { -1. } else { 1. };
        BarSeed {
            point: if axis == 0 { [along, across] } else { [across, along] },
            direction: if axis == 0 { [facing, 0.] } else { [0., facing] },
            width: f64::from(self.width),
            threshold: f64::from(self.cutoff) * 0.5,
            inverted: self.flags & INVERTED != 0,
        }
    }

    /// Return ordered pixel endpoints of the observed run regardless of contact facing.
    fn interval(self) -> (i32, i32) {
        let along = i32::from(self.along);
        let width = i32::from(self.width);
        if self.flags & NEGATIVE != 0 {
            (along - width, along)
        } else {
            (along, along + width)
        }
    }

    /// Require equal physical polarity/facing and overlapping run intervals with the two-pixel association margin.
    fn coherent(self, other: Self) -> bool {
        if (self.flags ^ other.flags) & (INVERTED | NEGATIVE) != 0 {
            return false;
        }
        let (start, end) = self.interval();
        let (other_start, other_end) = other.interval();
        start <= other_end + 2 && other_start <= end + 2
    }

    /// Attach lineage and a facing normal derived only from first/last real contacts; span is cardinal-profile separation in pixels.
    fn tracked(self, track: &Track, first: Self, last: Self) -> TrackedSeed {
        let observation = self.observation(track.axis);
        let along = f64::from(last.along) - f64::from(first.along);
        let across = f64::from(last.profile) - f64::from(first.profile);
        let length = along.hypot(across);
        let mut direction = observation.direction;
        if length != 0. {
            // Construct the physical facing normal from two actual source
            // observations, never from fitted endpoints.
            let axis = usize::from(track.axis);
            let facing = if across * observation.direction[axis] < 0. { -1. } else { 1. };
            direction[axis] = facing * across / length;
            direction[1 - axis] = -facing * along / length;
        }
        TrackedSeed {
            observation,
            #[cfg(test)]
            lineage: track.lineage,
            direction,
            span: across.abs(),
        }
    }
}

// Thirty-six bytes. First two are inline; len counts zero to three pooled contacts.
// After four observations these are the two most recent power-of-two
// checkpoints and the latest contact. Every coordinate/cutoff remains observed.
#[derive(Clone, Copy)]
struct Track {
    lineage: u32,
    first: Contact,
    second: Contact,
    contacts: [u16; 3],
    len: u8,
    axis: u8,
    observations: u16,
}

impl Track {
    const EMPTY: Self = Self {
        lineage: 0, first: Contact::EMPTY, second: Contact::EMPTY,
        contacts: [NONE; 3], len: 0, axis: 0, observations: 0,
    };

    /// Read the first or pooled retained observation; the caller supplies an index within the live prefix.
    fn retained(&self, index: usize, contacts: &[Contact]) -> Contact {
        if index == 0 { self.first } else { contacts[usize::from(self.contacts[index - 1])] }
    }

    /// Read an actual retained observation, including the inline second contact, without synthesizing endpoints.
    fn representative(&self, index: usize, contacts: &[Contact]) -> Contact {
        match index {
            0 => self.first,
            1 => self.second,
            _ => self.retained(index - 1, contacts),
        }
    }
}

#[derive(Clone, Copy)]
struct Entry {
    along: u16,
    track: u16,
}

struct ProfileBank {
    entries: Box<[Entry]>,
    len: usize,
    retiring: usize,
    coordinate: u16,
    axis: u8,
}

impl ProfileBank {
    /// Initialize bounded owner state or its profile/matching substate; no borrowed image is retained.
    fn new() -> Self {
        Self {
            entries: (0..PROFILE_CAPACITY)
                .map(|_| Entry { along: 0, track: NONE })
                .collect::<Vec<_>>()
                .into_boxed_slice(),
            len: 0,
            retiring: 0,
            coordinate: 0,
            axis: 0,
        }
    }

    /// Binary-search the immutable along-sorted live bank prefix for the first coordinate not below the query.
    fn lower_bound(&self, along: i32) -> usize {
        let mut low = 0;
        let mut high = self.len;
        while low < high {
            let middle = low + (high - low) / 2;
            if i32::from(self.entries[middle].along) < along {
                low = middle + 1;
            } else {
                high = middle;
            }
        }
        low
    }
}

#[derive(Clone, Copy)]
struct Score {
    residual: i64,
    denominator: i64,
}

impl Score {
    /// Compare production samples/masks against the independent scalar oracle, including exact value bits where asserted.
    fn compare(self, other: Self) -> Ordering {
        // Compare exact source-coordinate prediction errors. Neither age nor
        // storage order arbitrarily resolves equally supported independent edges.
        (self.residual * other.denominator)
            .cmp(&(other.residual * self.denominator))
    }
}

#[derive(Clone, Copy)]
struct Pending {
    contact: Contact,
    axis: u8,
    bank: u8,
    next: usize,
    upper: i32,
    initialized: bool,
    best: Option<(u16, Score)>,
    tied: bool,
}

impl Pending {
    /// Initialize bounded owner state or its profile/matching substate; no borrowed image is retained.
    fn new(seed: BarSeed) -> Self {
        let axis = u8::from(seed.direction[1] != 0.);
        Self {
            contact: Contact::from_seed(seed, axis),
            axis,
            bank: 0,
            next: 0,
            upper: 0,
            initialized: false,
            best: None,
            tied: false,
        }
    }
}

/// Outcome of bounded streaming association; closed representatives are copied observations.
#[derive(Clone, Copy, Debug)]
pub(super) enum ClosedStep {
    /// Copied actual representative contacts for one closed lineage; unused array entries are None.
    Closed([Option<TrackedSeed>; REPRESENTATIVES]),
    /// Bounded work finished; resume with the same source and preserved scratch.
    Progress,
    /// All configured source work is exhausted; not a statement that no barcode exists.
    Complete,
    /// Original absolute deadline reached; pending acquisition/closure state is retained internally.
    Deadline,
    /// Fixed resource capacity exhausted; pending source evidence is retained and search is not complete.
    WorkLimit,
}

/// Fixed-storage source-track owner; exhaustion preserves a pending contact rather than claiming completion.
pub(super) struct ClosedSearch {
    search: BarSearch,
    contacts: Box<[Contact]>,
    tracks: Box<[Track]>,
    banks: [ProfileBank; 3],
    contact_high: usize,
    track_high: usize,
    contact_free: u16,
    track_free: u16,
    lineage: u32,
    pending: Option<Pending>,
    ready: Option<[Option<TrackedSeed>; REPRESENTATIVES]>,
    work_limit: bool,
}

impl ClosedSearch {
    /// Initialize bounded owner state or its profile/matching substate; no borrowed image is retained.
    pub(super) fn new() -> Self {
        Self {
            search: BarSearch::new(),
            contacts: (0..CONTACT_CAPACITY).map(|_| Contact::EMPTY).collect::<Vec<_>>().into_boxed_slice(),
            tracks: (0..CONTACT_CAPACITY).map(|_| Track::EMPTY).collect::<Vec<_>>().into_boxed_slice(),
            banks: [ProfileBank::new(), ProfileBank::new(), ProfileBank::new()],
            contact_high: 0,
            track_high: 0,
            contact_free: NONE,
            track_free: NONE,
            lineage: 0,
            pending: None,
            ready: None,
            work_limit: false,
        }
    }

    /// Discard all reachable tracks, banks and pending/closed observations without reallocating storage.
    pub(super) fn reset(&mut self) {
        self.search.reset();
        for bank in &mut self.banks {
            bank.len = 0;
            bank.retiring = 0;
        }
        // Unreachable old slots need no clearing and retain no image borrow.
        self.contact_high = 0;
        self.track_high = 0;
        self.contact_free = NONE;
        self.track_free = NONE;
        self.lineage = 0;
        self.pending = None;
        self.ready = None;
        self.work_limit = false;
    }

    /// Perform at most 64 acquisition/history/retirement units. Deadline expiry preserves consumed contacts and copied closures; resource exhaustion is WorkLimit, never evidence of complete search.
    pub(super) fn advance(
        &mut self,
        image: MatrixImage<'_>,
        scratch: &mut [i16],
        deadline: f64,
        admit: impl Fn(BarSeed) -> bool,
    ) -> ClosedStep {
        if expired(deadline) {
            return ClosedStep::Deadline;
        }
        if self.work_limit {
            return ClosedStep::WorkLimit;
        }
        let mut units = 0;
        loop {
            // A unit is one history contact, one retirement entry, one commit,
            // or one bounded BarSearch acquisition advance. Never cache the clock.
            if expired(deadline) {
                return ClosedStep::Deadline;
            }
            if let Some(seeds) = self.ready.take() {
                return ClosedStep::Closed(seeds);
            }
            if units == UNITS {
                return ClosedStep::Progress;
            }
            let location = self.search.location();
            if self.retire_one(location) {
                units += 1;
                continue;
            }
            if self.pending.is_some() {
                self.match_one();
                units += 1;
                if self.work_limit {
                    return if expired(deadline) { ClosedStep::Deadline } else { ClosedStep::WorkLimit };
                }
                continue;
            }
            if location.0 == 2 {
                return ClosedStep::Complete;
            }
            units += 1;
            match self.search.advance(image, scratch, deadline, &admit) {
                SearchStep::Seed(seed) => {
                    // Preserve an admitted consumed observation BEFORE any poll,
                    // closure, matching yield, or capacity decision. The source
                    // proposal predicate supplies no track/guard evidence.
                    self.pending = Some(Pending::new(seed));
                }
                SearchStep::Progress => return ClosedStep::Progress,
                SearchStep::Complete => {} // Flush every old bank before Complete.
                SearchStep::Deadline => return ClosedStep::Deadline,
            }
        }
    }

    /// Retire one stale bank entry; only a track's latest occurrence may close it, publishing copied representatives before recycling storage.
    fn retire_one(&mut self, (axis, profile): (u8, usize)) -> bool {
        let oldest = self.banks.iter().enumerate()
            .filter(|(_, bank)| bank.len != 0
                && (bank.axis != axis || profile > usize::from(bank.coordinate) + 6))
            .min_by_key(|(_, bank)| (bank.axis, bank.coordinate))
            .map(|(index, _)| index);
        let Some(index) = oldest else { return false; };
        let bank = &mut self.banks[index];
        if bank.retiring == bank.len {
            bank.len = 0;
            bank.retiring = 0;
            return true;
        }
        let slot = bank.entries[bank.retiring].track;
        bank.retiring += 1;
        let track = self.tracks[usize::from(slot)];
        if track.lineage == 0 || track.axis != bank.axis {
            return true;
        }
        let last = track.retained(usize::from(track.len), &self.contacts);
        if last.profile != bank.coordinate {
            return true;
        }
        let first = track.first;
        let mut representatives = [None; REPRESENTATIVES];
        let mut count = 0;
        let retained = usize::from(track.len) + 1 + usize::from(track.observations >= 2);
        for i in 0..retained {
            let contact = track.representative(i, &self.contacts);
            if (0..i).any(|j| track.representative(j, &self.contacts) == contact) {
                continue;
            }
            representatives[count] = Some(contact.tracked(&track, first, last));
            count += 1;
        }
        // At most one closed group waits here. Acquisition/retirement cannot
        // overwrite it; deadline expiry keeps the complete copied group intact.
        self.ready = Some(representatives);
        for &contact in &track.contacts[..usize::from(track.len)] {
            self.contacts[usize::from(contact)].along = self.contact_free;
            self.contact_free = contact;
        }
        self.tracks[usize::from(slot)].lineage = 0;
        self.tracks[usize::from(slot)].contacts[0] = self.track_free;
        self.track_free = slot;
        true
    }

    /// Inspect one eligible history contact for the pending observation; stale occurrences cannot match twice and exact ties start independent tracks.
    fn match_one(&mut self) {
        let mut pending = self.pending.take().expect("recorded source contact");
        while pending.bank != 3 {
            let bank = &self.banks[usize::from(pending.bank)];
            let delta = i32::from(pending.contact.profile) - i32::from(bank.coordinate);
            if bank.len == 0 || bank.axis != pending.axis || !(1..=6).contains(&delta) {
                pending.bank += 1;
                pending.initialized = false;
                continue;
            }
            if !pending.initialized {
                // Original entering-edge continuity: delta + one source pixel.
                let along = i32::from(pending.contact.along);
                pending.next = bank.lower_bound(along - delta - 1);
                pending.upper = along + delta + 1;
                pending.initialized = true;
            }
            if pending.next == bank.len
                || i32::from(bank.entries[pending.next].along) > pending.upper
            {
                pending.bank += 1;
                pending.initialized = false;
                continue;
            }
            let entry = bank.entries[pending.next];
            pending.next += 1;
            let track = self.tracks[usize::from(entry.track)];
            if track.lineage != 0 && track.axis == pending.axis {
                let first = track.first;
                let last = track.retained(usize::from(track.len), &self.contacts);
                // A stale index cannot consume a track a second time, including
                // one already updated by another current-profile observation.
                if last.profile == bank.coordinate && last.coherent(pending.contact) {
                    let displacement = pending.contact.along.abs_diff(last.along);
                    if i32::from(displacement) <= delta + 1 {
                        let extent = i64::from(last.profile) - i64::from(first.profile);
                        let (residual, denominator) = if extent == 0 {
                            (i64::from(displacement), 1)
                        } else {
                            (((i64::from(pending.contact.along) - i64::from(last.along)) * extent
                                - (i64::from(last.along) - i64::from(first.along)) * i64::from(delta)).abs(), extent)
                        };
                        let score = Score { residual, denominator };
                        match pending.best {
                            None => { pending.best = Some((entry.track, score)); pending.tied = false; }
                            Some((_, best)) => match score.compare(best) {
                                Ordering::Less => { pending.best = Some((entry.track, score)); pending.tied = false; }
                                Ordering::Equal => pending.tied = true,
                                Ordering::Greater => {}
                            },
                        }
                    }
                }
            }
            self.pending = Some(pending);
            return;
        }
        // Exact unresolved ties start a separate edge rather than merging two
        // independent labels. A later source contact can establish its support.
        let matched = if pending.tied { None } else { pending.best.map(|(slot, _)| slot) };
        if !self.commit(pending.contact, pending.axis, matched) {
            self.pending = Some(pending);
            self.work_limit = true;
        }
    }

    /// Reserve bank/track/contact capacity before updating support. Recycle retired slots and retain dyadic checkpoints; failure leaves the consumed observation pending.
    fn commit(&mut self, contact: Contact, axis: u8, matched: Option<u16>) -> bool {
        let current = self.banks.iter().position(|bank| bank.len != 0
            && bank.axis == axis && bank.coordinate == contact.profile)
            .or_else(|| self.banks.iter().position(|bank| bank.len == 0));
        let Some(current) = current else { return false; };
        if self.banks[current].len == PROFILE_CAPACITY {
            return false;
        }
        let track = matched.map(|slot| self.tracks[usize::from(slot)]);
        let needs_contact = track.is_some_and(|track| track.len != 3);
        if needs_contact && self.contact_free == NONE && self.contact_high == CONTACT_CAPACITY {
            return false;
        }
        if matched.is_none() && self.track_free == NONE && self.track_high == CONTACT_CAPACITY {
            return false;
        }
        let slot = matched.unwrap_or_else(|| {
            if self.track_free != NONE {
                let slot = self.track_free;
                self.track_free = self.tracks[usize::from(slot)].contacts[0];
                slot
            } else {
                let slot = self.track_high as u16;
                self.track_high += 1;
                slot
            }
        });
        let mut track = track.unwrap_or_else(|| {
            // The source image contract is <=100M pixels, so both complete
            // cardinal contact streams together fit a nonzero u32 lineage.
            self.lineage += 1;
            Track {
                lineage: self.lineage, first: contact, second: Contact::EMPTY, contacts: [NONE; 3],
                len: 0, axis, observations: 1,
            }
        });
        if matched.is_some() {
            // One observation per configured profile bounds this count below
            // u16::MAX even for the maximum legal source dimension.
            track.observations += 1;
            if track.observations == 2 {
                track.second = contact;
            }
            if track.len != 3 {
                let cell = if self.contact_free != NONE {
                    let cell = self.contact_free;
                    self.contact_free = self.contacts[usize::from(cell)].along;
                    cell
                } else {
                    let cell = self.contact_high as u16;
                    self.contact_high += 1;
                    cell
                };
                self.contacts[usize::from(cell)] = contact;
                track.contacts[usize::from(track.len)] = cell;
                track.len += 1;
                if track.len == 3 {
                    // Contact two remains the first interior checkpoint.
                    self.contacts[usize::from(track.contacts[1])] = contact;
                }
            } else {
                if track.observations.is_power_of_two() {
                    self.contacts[usize::from(track.contacts[0])] =
                        self.contacts[usize::from(track.contacts[1])];
                    self.contacts[usize::from(track.contacts[1])] = contact;
                }
                self.contacts[usize::from(track.contacts[2])] = contact;
            }
        }
        self.tracks[usize::from(slot)] = track;
        let bank = &mut self.banks[current];
        if bank.len == 0 {
            bank.coordinate = contact.profile;
            bank.axis = axis;
            bank.retiring = 0;
        }
        bank.entries[bank.len] = Entry { along: contact.along, track: slot };
        bank.len += 1;
        true
    }
}

/// Compare the caller's absolute clock deadline without granting a fresh budget.
#[inline]
fn expired(deadline: f64) -> bool {
    crate::clock::perf_counter() >= deadline
}

#[cfg(test)]
#[path = "closed_tracks_tests.rs"]
mod tests;
