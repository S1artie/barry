// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Scan sequencing over one workspace and one original absolute deadline.
//!
//! Ordinary linear and structurally distinct families have independent sources.
//! Only validated payloads enter common result admission and retirement.
//! Source actors own their scratch, while this thread owns the final output.
//! All image dimensions/stride are pixels/bytes for an already validated gray
//! view; `perf_counter` deadlines are absolute seconds, including infinity.
//!
//! Borrowed image readers are bounded by source drain and retirement before
//! the public operation returns.
// One-time import of authenticated adapted Rust; recognition arithmetic preserved.
use crate::algorithm::*;
use crate::options::FrameMode;
use crate::SymbologySelection;

/// No pending localization request; also the terminal scan action.
pub const DONE: i64 = 0_i64;

/// Request the ordinary-linear localization opportunity.
pub const PRIMARY: i64 = 1_i64;

/// Sequencing state only: each operation borrows the workspace's live decoder
/// and search owners rather than retaining a second mutable state graph.
#[derive(Debug)]
pub struct ScanCoordinator {
    /// Reusable stripe-context finder for no-result recovery.
    pub seeds: StripeSeedKernel,
    /// Fixed 128 proposal slots copied from each localization reply.
    pub candidates: RegionSlots,
    /// Number of validated decoder records currently live.
    pub count: i64,
    /// Stop reason: 0 complete, 1 deadline, 2 output capacity, 3 work limit.
    pub stop_code: i64,
    /// True only when final stop reason is zero, not merely when count is nonzero.
    pub complete: bool,
    /// Accumulated localization wall intervals in milliseconds.
    pub localization_ms: f64,
    /// Original absolute `perf_counter` deadline in seconds; infinity is unlimited.
    pub deadline: f64,
    /// Caller output cap, validated by `start` to be in `1..=128`.
    pub max_regions: i64,
    /// Sequencing phase: primary 0, measured recovery 1, terminal 4.
    pub stage: i64,
    /// Outstanding `DONE`/`PRIMARY` action tag.
    pub awaiting: i64,
    /// Whether the outstanding action has received its single reply.
    pub reply_ready: bool,
    /// Sticky observation of bounded work exhaustion in a decoder/search stage.
    pub work_limited: bool,
    /// Sticky observation of caller output-capacity exhaustion.
    pub capacity_limited: bool,
    /// Monotonic QR-source prefix already sent to the serial decoder.
    pub matrix_seen_count: i64,
    /// Monotonic Data Matrix source prefix already sent to the serial decoder.
    pub datamatrix_seen_count: i64,
    /// Monotonic PDF417 source prefix already sent to the serial decoder.
    pub pdf417_seen_count: usize,
    /// Monotonic Aztec source prefix already sent to the serial decoder.
    aztec_seen_count: usize,
    /// Monotonic MaxiCode source prefix already sent to the serial decoder.
    maxicode_seen_count: usize,
    /// Monotonic DataBar source prefix already sent to the serial decoder.
    databar_seen_count: usize,
    /// Monotonic DotCode source prefix already sent to the serial decoder.
    dotcode_seen_count: usize,
    /// Monotonic Han Xin source prefix already sent to the serial decoder.
    han_xin_seen_count: usize,
}

impl ScanCoordinator {
    /// Construct fixed proposal/context scratch and begin in terminal state.
    /// Record membership is allocated only through this constructor's pool borrow.
    pub fn new(records: &mut RecordPool) -> Self {
        Self {
            seeds: StripeSeedKernel::new(records),
            candidates: records.region_slots(128),
            count: 0,
            stop_code: 0,
            complete: true,
            localization_ms: 0.,
            deadline: 0.,
            max_regions: 0,
            stage: 4,
            awaiting: DONE,
            reply_ready: false,
            work_limited: false,
            capacity_limited: false,
            matrix_seen_count: 0,
            datamatrix_seen_count: 0,
            pdf417_seen_count: 0,
            aztec_seen_count: 0,
            maxicode_seen_count: 0,
            databar_seen_count: 0,
            dotcode_seen_count: 0,
            han_xin_seen_count: 0,
        }
    }

    /// Begin a scan, clearing logical state in the shared decoder and search.
    /// Panics unless `max_regions` is `1..=128`.
    /// The same original absolute deadline is passed through every later stage.
    pub fn start(&mut self, decoder: &mut RegionDecoderKernel, search: &mut LocalizationCoordinator, deadline: f64, max_regions: i64) {
    if !(1..=128).contains(&max_regions) {
        panic!("{}", "invalid canonical scan limits".to_string());
    }
    { let __barry_value = deadline; self.deadline = __barry_value; };
    { let __barry_value = max_regions; self.max_regions = __barry_value; };
    { let __barry_value = 0_i64; self.count = __barry_value; };
    { let __barry_value = 0_i64; self.stop_code = __barry_value; };
    { let __barry_value = false; self.complete = __barry_value; };
    { let __barry_value = 0.0_f64; self.localization_ms = __barry_value; };
    { let __barry_value = 0_i64; self.stage = __barry_value; };
    { let __barry_value = DONE; self.awaiting = __barry_value; };
    { let __barry_value = false; self.reply_ready = __barry_value; };
    { let __barry_value = false; self.work_limited = __barry_value; };
    { let __barry_value = false; self.capacity_limited = __barry_value; };
    { let __barry_value = 0_i64; self.matrix_seen_count = __barry_value; };
    { let __barry_value = 0_i64; self.datamatrix_seen_count = __barry_value; };
    self.pdf417_seen_count = 0;
    self.aztec_seen_count = 0;
    self.maxicode_seen_count = 0;
    self.databar_seen_count = 0;
    self.dotcode_seen_count = 0;
    self.han_xin_seen_count = 0;
    decoder.reset_records();
    search.start(deadline, max_regions);
    { let __barry_value = search.requested.has_linear(); search.reserve_linear_work = __barry_value; }; }

    /// Run the measured locator once in the outstanding ordinary-linear slot.
    fn locate_linear(&mut self, records: &RecordPool, search: &mut LocalizationCoordinator, image: MatrixImage<'_>) {
        assert!(self.awaiting == PRIMARY && !self.reply_ready, "missing linear request");
        let started = perf_counter();
        let interval = search.sources.localization_scope();
        search.locate_linear(records, image, started);
        drop(interval);
        self.reply_ready = true;
    }

    /// Sort validated results and finalize sticky partial-status precedence:
    /// deadline, then capacity, then work limit. Returns the terminal action.
    pub fn _finish(&mut self, records: &RecordPool, decoder: &RegionDecoderKernel, search: &LocalizationCoordinator) -> i64 { decoder._sort_records(records);
    { let __barry_value = decoder.count.clone(); self.count = __barry_value; };
    self.localization_ms += search.localization_ms.clone();
    self.finish_status(search);
    { let __barry_value = 4_i64; self.stage = __barry_value; };
    { let __barry_value = DONE; self.awaiting = __barry_value; };
    { let __barry_value = false; self.reply_ready = __barry_value; };
    return DONE; }

    fn finish_status(&mut self, search: &LocalizationCoordinator) {
        self.stop_code = merge_recognition_stops(self.stop_code, search.stop_code);
        self.capacity_limited |= search.capacity_limited;
        self.work_limited |= search.work_limited;
        if perf_counter() >= self.deadline || self.stop_code == 1 {
            self.stop_code = 1;
        } else if self.capacity_limited {
            self.stop_code = 2;
        } else if self.work_limited && self.stop_code == 0 {
            self.stop_code = 3;
        }
        self.complete = self.stop_code == 0;
    }

    /// Run only the requested linear phase interval under the original deadline.
    fn _decode(&mut self, records: &RecordPool, decoder: &mut RegionDecoderKernel,
        pixels: BarryGray, width: i64, height: i64, stride: i64, regions: RegionSlots,
        count: i64, require_source_extent: bool, primary: bool, first_phase: i64, last_phase: i64) {
        decoder.phase_start = first_phase;
        decoder.phase_end = last_phase;
        self.count = decoder.decode_into(records, pixels, width, height, stride, regions, count,
            self.deadline, require_source_extent, false, self.max_regions, primary, true, 0);
        decoder.phase_start = 0;
        decoder.phase_end = 3;
        self._observe_decoder(decoder);
    }

    /// Merge decoder partial status without clearing earlier stop observations.
    pub fn _observe_decoder(&mut self, decoder: &RegionDecoderKernel) { if decoder.stop_code.clone() == 1_i64 {
        { let __barry_value = 1_i64; self.stop_code = __barry_value; };
    } else if decoder.stop_code.clone() == 2_i64 {
        { let __barry_value = true; self.capacity_limited = __barry_value; };
    } else if (decoder.stop_code.clone() == 3_i64) || (!decoder.complete.clone()) {
        { let __barry_value = true; self.work_limited = __barry_value; };
    } }

    /// Decode only newly published serial PDF417 candidates. Attached actors
    /// handle their own outputs instead, so the same source is not decoded twice.
    fn decode_pdf417_ready(&mut self, records: &RecordPool, decoder: &mut RegionDecoderKernel,
        search: &LocalizationCoordinator, image: MatrixImage<'_>) {
        let Some(pdf417) = search.pdf417.as_deref() else { return; };
        if search.sources.attached() { return; }
        let candidates = pdf417.candidates();
        assert!(self.pdf417_seen_count <= candidates.len(), "PDF417 source progress regressed");
        if self.pdf417_seen_count != candidates.len() {
            self.count = decoder.decode_pdf417_candidates(records, image,
                &candidates[self.pdf417_seen_count..], self.deadline, self.max_regions);
            self.pdf417_seen_count = candidates.len();
            self._observe_decoder(decoder);
        }
    }

    /// Decode the newly fitted serial Aztec bodies exactly once. Attached actors
    /// retain their own decoder outputs and never send them through this lane.
    fn decode_aztec_ready(&mut self, records: &RecordPool, decoder: &mut RegionDecoderKernel,
        search: &LocalizationCoordinator, image: MatrixImage<'_>) {
        if search.sources.attached() { return; }
        let count = search.aztec.count();
        assert!(self.aztec_seen_count <= count, "Aztec source progress regressed");
        if self.aztec_seen_count != count {
            self.count = decoder.decode_aztec_candidates(records, image, &search.aztec,
                self.aztec_seen_count, self.deadline, self.max_regions);
            self.aztec_seen_count = count;
            self._observe_decoder(decoder);
        }
    }

    /// Decode only the new fitted MaxiCode prefix; attached actors retain their
    /// own outputs for canonical retirement and final drain.
    fn decode_maxicode_ready(&mut self, records: &RecordPool, decoder: &mut RegionDecoderKernel,
        search: &LocalizationCoordinator, image: MatrixImage<'_>) {
        if search.sources.attached() { return; }
        let count = search.maxicode.count();
        assert!(self.maxicode_seen_count <= count, "MaxiCode source progress regressed");
        if self.maxicode_seen_count != count {
            self.count = decoder.decode_maxicode_candidates(records, image, &search.maxicode,
                self.maxicode_seen_count, self.deadline, self.max_regions);
            self.maxicode_seen_count = count;
            self._observe_decoder(decoder);
        }
    }

    fn decode_databar_ready(&mut self, records: &RecordPool, decoder: &mut RegionDecoderKernel,
        search: &LocalizationCoordinator, image: MatrixImage<'_>) {
        if search.sources.attached() { return; }
        let count = search.databar.count();
        assert!(self.databar_seen_count <= count, "DataBar source progress regressed");
        if self.databar_seen_count != count {
            self.count = decoder.decode_databar_candidates(records, image, &search.databar,
                self.databar_seen_count, self.deadline, self.max_regions);
            self.databar_seen_count = count;
            self._observe_decoder(decoder);
        }
    }

    fn decode_dotcode_ready(&mut self, records: &RecordPool, decoder: &mut RegionDecoderKernel,
        search: &LocalizationCoordinator, image: MatrixImage<'_>) {
        if search.sources.attached() { return; }
        let count = search.dotcode.count();
        assert!(self.dotcode_seen_count <= count, "DotCode source progress regressed");
        if self.dotcode_seen_count != count {
            self.count = decoder.decode_dotcode_candidates(records, image, &search.dotcode,
                self.dotcode_seen_count, self.deadline, self.max_regions);
            self.dotcode_seen_count = count;
            self._observe_decoder(decoder);
        }
    }

    fn decode_han_xin_ready(&mut self, records: &RecordPool, decoder: &mut RegionDecoderKernel,
        search: &LocalizationCoordinator, image: MatrixImage<'_>) {
        if search.sources.attached() { return; }
        let count = search.han_xin.count();
        assert!(self.han_xin_seen_count <= count, "Han Xin source progress regressed");
        if self.han_xin_seen_count != count {
            self.count = decoder.decode_han_xin_candidates(records, image, &search.han_xin,
                self.han_xin_seen_count, self.deadline, self.max_regions);
            self.han_xin_seen_count = count;
            self._observe_decoder(decoder);
        }
    }


    /// Advance until a localization action is needed or scanning terminates.
    ///
    /// Ready independent results can retire before linear decoding.
    /// Measured recovery is reserved for a primary sequence with no accepted result.
    /// Expiry never renews the clock.
    pub(crate) fn advance(&mut self, records: &RecordPool, decoder: &mut RegionDecoderKernel, search: &mut LocalizationCoordinator, pixels: BarryGray, width: i64, height: i64, stride: i64) -> i64 { while self.stage != 4_i64 {
        if perf_counter() >= self.deadline {
            { let __barry_value = 1_i64; self.stop_code = __barry_value; };
            return self._finish(records, decoder, search);
        }
        if self.stage == 0_i64 {
            if self.reply_ready {
                let image = MatrixImage { pixels, width, height, stride };
                if search.poll_ready_sources(records, decoder, image) {
                    search.commit_source_ready(records, decoder, image, self.max_regions);
                    self.count = decoder.count;
                    self._observe_decoder(decoder);
                    continue;
                }
                self.decode_pdf417_ready(records, decoder, search, image);
                { let __barry_value = DONE; self.awaiting = __barry_value; };
                { let __barry_value = false; self.reply_ready = __barry_value; };
                self._decode(records, decoder, pixels, width, height, stride,
                    search.linear_regions, search.linear_count, false, true, 0, 1);
                if (self.stop_code == 1_i64) || self.capacity_limited {
                    return self._finish(records, decoder, search);
                }
            }
            let action: i64 = search.advance(records, pixels.clone(), width, height, stride, Some(decoder));
            if action == LINEAR_VIEW {
                { let __barry_value = PRIMARY; self.awaiting = __barry_value; };
                return PRIMARY;
            }
            let _i: i64;
            if action == SOURCE_READY {
                search.commit_source_ready(records, decoder, MatrixImage { pixels, width, height, stride }, self.max_regions);
                self.count = decoder.count;
                self._observe_decoder(decoder);
                continue;
            }
            if action == PDF417_READY {
                self.decode_pdf417_ready(records, decoder, search, MatrixImage { pixels, width, height, stride });
                continue;
            }
            if action == AZTEC_READY {
                self.decode_aztec_ready(records, decoder, search, MatrixImage { pixels, width, height, stride });
                continue;
            }
            if action == MAXICODE_READY {
                self.decode_maxicode_ready(records, decoder, search, MatrixImage { pixels, width, height, stride });
                continue;
            }
            if action == DATABAR_READY {
                self.decode_databar_ready(records, decoder, search, MatrixImage { pixels, width, height, stride });
                continue;
            }
            if action == DOTCODE_READY {
                self.decode_dotcode_ready(records, decoder, search, MatrixImage { pixels, width, height, stride });
                continue;
            }
            if action == HAN_XIN_READY {
                self.decode_han_xin_ready(records, decoder, search, MatrixImage { pixels, width, height, stride });
                continue;
            }
            if action == DATA_MATRIX_READY {
                if search.datamatrix_count.clone() < self.datamatrix_seen_count {
                    panic!("{}", "Data Matrix source progress regressed".to_string());
                }
                let mut fresh_dm: i64 = 0_i64;
                let datamatrix = &search.datamatrix;
                for i in self.datamatrix_seen_count..search.datamatrix_count.clone() {
                    let dm_destination: &RefCell<ProposalRegion> = self.candidates.get(records, fresh_dm);
                    let dm_source: &RefCell<ProposalRegion> = datamatrix.regions.get(records, i);
                    proposal_copy(dm_destination, dm_source);
                    { let __barry_value = 1_i64; dm_destination.borrow_mut().matrix_family = __barry_value; };
                    fresh_dm += 1_i64;
                }
                { let __barry_value = search.datamatrix_count.clone(); self.datamatrix_seen_count = __barry_value; };
                if fresh_dm == 0_i64 {
                    continue;
                }
                let mut dm_pending: i64 = 1_i64;
                if !search.linear_done.clone() {
                    dm_pending += 1_i64;
                }
                if !search.matrix_done.clone() {
                    dm_pending += 1_i64;
                }
                if !search.datamatrix_done.clone() {
                    dm_pending += 1_i64;
                }
                dm_pending += i64::from(!search.aztec_done);
                dm_pending += i64::from(!search.maxicode_done);
                dm_pending += i64::from(!search.databar_done);
                dm_pending += i64::from(!search.dotcode_done);
                dm_pending += i64::from(!search.han_xin_done);
                { let __barry_value = decoder.decode_matrix_regions(records, pixels.clone(), width, height, stride, self.candidates, fresh_dm, self.deadline, self.max_regions, 0_i64, dm_pending); self.count = __barry_value; };
                self._observe_decoder(decoder);
                continue;
            }
            if action == MATRIX_READY {
                let matrix = &search.matrix;
                if search.matrix_count.clone() < self.matrix_seen_count {
                    panic!("{}", "matrix source progress regressed".to_string());
                }
                let mut fresh_matrix: i64 = 0_i64;
                for i in self.matrix_seen_count..search.matrix_count.clone() {
                    let destination: &RefCell<ProposalRegion> = self.candidates.get(records, fresh_matrix);
                    let source: &RefCell<ProposalRegion> = matrix.regions.get(records, i);
                    proposal_copy(destination, source);
                    fresh_matrix += 1_i64;
                }
                { let __barry_value = search.matrix_count.clone(); self.matrix_seen_count = __barry_value; };
                let mut pending: i64 = 1_i64;
                if !search.linear_done.clone() {
                    pending += 1_i64;
                }
                if !search.matrix_done.clone() {
                    pending += 1_i64;
                }
                if !search.datamatrix_done.clone() {
                    pending += 1_i64;
                }
                pending += i64::from(!search.aztec_done);
                pending += i64::from(!search.maxicode_done);
                pending += i64::from(!search.databar_done);
                pending += i64::from(!search.dotcode_done);
                { let __barry_value = decoder.decode_matrix_regions(records, pixels.clone(), width, height, stride, self.candidates, fresh_matrix, self.deadline, self.max_regions, 0_i64, pending); self.count = __barry_value; };
                self._observe_decoder(decoder);
                continue;
            }
            if action != LOCALIZATION_DONE {
                panic!("{}", "unknown composite localization action".to_string());
            }
            if search.stop_code.clone() == 1_i64 {
                { let __barry_value = 1_i64; self.stop_code = __barry_value; };
            } else if search.stop_code.clone() == 2_i64 {
                { let __barry_value = true; self.capacity_limited = __barry_value; };
            } else if search.stop_code.clone() == 3_i64 {
                { let __barry_value = true; self.work_limited = __barry_value; };
            }
            if self.stop_code == 1_i64 {
                return self._finish(records, decoder, search);
            }
            if !search.requested.has_linear() {
                return self._finish(records, decoder, search);
            }
            self._decode(records, decoder, pixels, width, height, stride,
                search.linear_regions, search.linear_count, false, true, 1, 3);
            if self.stop_code == 1_i64 {
                return self._finish(records, decoder, search);
            }
            { let __barry_value = 1_i64; self.stage = __barry_value; };
        } else if self.stage == 1_i64 {
            if (self.count > 0_i64) || self.capacity_limited || (self.stop_code == 1_i64) {
                return self._finish(records, decoder, search);
            }
            if search.has_only_round_ink(MatrixImage { pixels, width, height, stride }) {
                return self._finish(records, decoder, search);
            }
            let started: f64 = perf_counter();
            let interval = search.sources.localization_scope();
            let seed_count = self.seeds.find_contexts(records, &mut decoder.numerics,
                pixels, width, height, stride, self.deadline);
            drop(interval);
            self.localization_ms += (perf_counter() - started) * 1000.0_f64;
            if self.seeds.stop_code.clone() == 1_i64 {
                { let __barry_value = 1_i64; self.stop_code = __barry_value; };
                return self._finish(records, decoder, search);
            }
            if seed_count > 0 {
                self._decode(records, decoder, pixels, width, height, stride,
                    self.seeds.regions, seed_count, true, false, 0, 3);
            }
            return self._finish(records, decoder, search);
        }
    }
    return DONE; }
}

/// Single owner of recognition state, search state, and their sequencing scratch.
#[derive(Debug)]
pub struct PortableWorkspace {
    /// Ordinary-linear and independent structural localization state.
    pub localizer: PortableCompositeLocalizer,
    /// Sole owner of canonical accepted records and decoding scratch.
    pub decoder: RegionDecoderKernel,
    /// Sequencing state borrowing the two owners above during a call.
    pub coordinator: ScanCoordinator,
    /// Localization milliseconds for the latest scan; zero for supplied decoding.
    pub localization_ms: f64,
    /// Latest operation completed without a deadline/capacity/work-limit stop.
    pub complete: bool,
    /// Latest operation's 0 complete / 1 deadline / 2 capacity / 3 work-limit code.
    pub stop_code: i64,
}

impl PortableWorkspace {
    /// Construct all workspace owners and their fixed record banks without
    /// borrowing an image or starting workers.
    pub fn new(records: &mut RecordPool) -> Self {
        let mut __field_localizer: PortableCompositeLocalizer;
        let mut __field_decoder: RegionDecoderKernel;
        let mut __field_coordinator: ScanCoordinator;
        let mut __field_localization_ms = 0.0;
        let mut __field_complete = false;
        let mut __field_stop_code = 0;
        '__ctor_37: {
            __field_localizer = PortableCompositeLocalizer::new(records);
            __field_decoder = RegionDecoderKernel::new(records);
            __field_coordinator = ScanCoordinator::new(records);
            __field_localization_ms = 0.0_f64;
            __field_complete = true;
            __field_stop_code = 0_i64;
        }
        PortableWorkspace {
            localizer: __field_localizer,
            decoder: __field_decoder,
            coordinator: __field_coordinator,
            localization_ms: __field_localization_ms,
            complete: __field_complete,
            stop_code: __field_stop_code,
        }
    }

    /// Bind the workspace's private source actors to its execution owner once.
    pub(crate) fn attach_sources(&mut self, client: crate::execution::FrameClient) {
        self.localizer.search.attach_sources(client);
    }

    /// Clear logical state only. Prior frame roots have already retired all
    /// readers; selecting an empty/expired call must not expose a previous call.
    pub(crate) fn set_symbologies(&mut self, requested: SymbologySelection) {
        self.localizer.search.set_symbologies(requested);
        self.decoder.set_symbologies(requested);
        self.decoder.reset_records();
        self.localizer.count = 0;
        self.localizer.complete = true;
        self.localizer.stop_code = 0;
        self.coordinator.count = 0;
        self.coordinator.complete = true;
        self.coordinator.stop_code = 0;
        self.coordinator.localization_ms = 0.;
        self.coordinator.stage = 4;
        self.coordinator.awaiting = DONE;
        self.coordinator.reply_ready = false;
        self.coordinator.work_limited = false;
        self.coordinator.capacity_limited = false;
        self.coordinator.matrix_seen_count = 0;
        self.coordinator.datamatrix_seen_count = 0;
        self.coordinator.pdf417_seen_count = 0;
        self.coordinator.aztec_seen_count = 0;
        self.coordinator.maxicode_seen_count = 0;
        self.coordinator.databar_seen_count = 0;
        self.coordinator.dotcode_seen_count = 0;
        self.localization_ms = 0.;
        self.complete = true;
        self.stop_code = 0;
    }

    /// Locate geometry only, preserving localization status. Returned proposals
    /// have not passed payload validation and are not successful decodes.
    pub(crate) fn find_regions(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64, max_regions: i64) -> i64 {
        let count: i64 = self.localizer.locate(records, pixels.clone(), width, height, stride, deadline, max_regions);
        { let __barry_value = self.localizer.complete.clone(); self.complete = __barry_value; };
        { let __barry_value = self.localizer.stop_code.clone(); self.stop_code = __barry_value; };
        return count;
    }

    /// Decode a counted, pool-retained supplied-geometry range without localization.
    /// Uses the original absolute deadline and propagates decoder partial status.
    #[cfg(test)]
    pub(crate) fn decode_regions(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, regions: RegionSlots, region_count: i64, deadline: f64) -> i64 {
        { let __barry_value = 0.0_f64; self.localization_ms = __barry_value; };
        let count: i64 = self.decoder.decode(records, pixels.clone(), width, height, stride, regions, region_count, deadline, false);
        { let __barry_value = self.decoder.complete; self.complete = __barry_value; };
        { let __barry_value = self.decoder.stop_code; self.stop_code = __barry_value; };
        return count;
    }

    /// Drive ordinary-linear localization and source actors for one borrowed image.
    ///
    /// Final drain joins all borrowed readers and commits only finished independent
    /// outputs before sorting. Retirement makes scratch reusable even after
    /// cancellation; no actor may retain the caller's image after return.
    pub(crate) fn scan(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64, max_regions: i64) -> i64 {
        let search = &mut self.localizer.search;
        self.coordinator.start(&mut self.decoder, search, deadline, max_regions);
        search.begin_sources(FrameMode::Scan);
        loop {
            let action: i64 = self.coordinator.advance(records, &mut self.decoder, search, pixels.clone(), width, height, stride);
            if action == DONE {
                break;
            }
            assert_eq!(action, PRIMARY);
            self.coordinator.locate_linear(records, search, MatrixImage { pixels, width, height, stride });
        }
        // Closing a logical scan is not enough to release borrowed image data:
        // acknowledge every actor first, then retire any finished independent partial.
        if search.sources.attached() {
            search.sources.drain_completed(records, &mut self.decoder,
                MatrixImage { pixels, width, height, stride }, max_regions, deadline);
            search.refresh_source_geometry(records);
            self.decoder._sort_records(records);
            self.coordinator.count = self.decoder.count;
            self.coordinator._observe_decoder(&self.decoder);
            self.coordinator.finish_status(search);
        }
        search.sources.retire();
        { let __barry_value = self.coordinator.localization_ms.clone(); self.localization_ms = __barry_value; };
        { let __barry_value = self.coordinator.complete.clone(); self.complete = __barry_value; };
        { let __barry_value = self.coordinator.stop_code.clone(); self.stop_code = __barry_value; };
        return self.coordinator.count.clone();
    }
}

/// Scan a borrowed gray slice using existing workspace storage.
///
/// Width/height are pixels, stride is bytes, and deadline is an absolute
/// `perf_counter` time in seconds. The validated caller provides the live
/// buffer extent and a `1..=128` cap. Returns the count of accepted records in
/// `workspace.decoder`, with partial/stop status retained on the workspace;
/// the slice is no longer read once this call returns.
///
/// Validated input has positive dimensions, `stride >= width`, and at least
/// `(height - 1) * stride + width` gray bytes; final-row padding may be omitted.
pub fn workspace_scan(records: &RecordPool, workspace: &mut PortableWorkspace, pixels: &[u8],
                      width: i64, height: i64, stride: i64,
                      deadline: f64, max_regions: i64) -> i64 {
    let view = BarryGray::new(pixels);
    workspace.scan(records, view, width, height, stride, deadline, max_regions)
}
