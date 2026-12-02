// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Private, bounded family actors shared by all execution backends.
//!
//! One original source opportunity per family/round is admitted. Each actor
//! retains its candidates while its single output slot is occupied: queue
//! pressure never drops evidence or manufactures a work-limit. Decode jobs have
//! scheduler priority, but outputs retire in canonical (round, family, candidate) order.
//!
//! Family order: DM, QR, PDF417, Aztec, MaxiCode, DataBar, DotCode, Han Xin. Geometry snapshots
//! carry original image-pixel coordinates, not decoded-success claims. Source and
//! decoder pools are disjoint: paused localization cannot be reset by decoding its output.
//! Mutexes protect each actor's private scratch; owner `RefCell` records never
//! cross threads. Poisoning is propagated as a panic, not silently recovered.
//!
//! Admission slices budget a finite original absolute deadline; infinity stays
//! infinite. Finishing a slice is not public deadline expiry. Eligibility is
//! rechecked at canonical retirement because earlier accepted records can change
//! same-body dedup and QR known-model dependencies after speculative execution.
use crate::algorithm::*;
use crate::aztec::source::{Candidate as AztecCandidate, Decoder as AztecDecoder,
    Frontend as AztecFrontend};
use crate::databar::source::{Candidate as DataBarCandidate, Constituents as DataBarConstituents,
    Decoder as DataBarDecoder, Frontend as DataBarFrontend};
use crate::dotcode::source::{Candidate as DotCodeCandidate, Decoder as DotCodeDecoder,
    Frontend as DotCodeFrontend};
use crate::hanxin::{Decoder as HanXinDecoder, source::{Candidate as HanXinCandidate,
    Frontend as HanXinFrontend}};
use crate::execution::{FrameClient, FramePriority, FrameTask, FrameTaskHandle};
use crate::maxicode::source::{Candidate as MaxiCodeCandidate, Decoder as MaxiCodeDecoder,
    Frontend as MaxiCodeFrontend};
use crate::options::FrameMode;
use crate::pdf417::{Pdf417Decoder, Pdf417Frontend, Pdf417Status};
use crate::pipeline::records::QrSourceIdentity;
use crate::{SymbologySelection, SymbologySet};
use std::sync::{Arc, Mutex, TryLockError};

/// Fixed family order used by watermarks and canonical retirement.
pub(super) const FAMILIES: usize = 8;
/// Maximum retained candidates per family; no per-frame queue growth.
const CAPACITY: usize = 128;
// Both authenticated pre-actor coordinators admit 128 source bodies even when
// the caller's output cap is smaller. Keep that search policy independent of
// the transport bank; rebuild/commit still enforce the caller's actual cap.
const SOURCE_LIMIT: usize = 128;
const PDF: usize = 2;
const AZTEC: usize = 3;
const MAXICODE: usize = 4;
const DATABAR: usize = 5;
const DOTCODE: usize = 6;
const HAN_XIN: usize = 7;

/// Materialize an observed Aztec body without payload sampling or correction.
pub(super) fn aztec_geometry(region: &RefCell<CNNRegion>, candidate: AztecCandidate,
    image: MatrixImage<'_>) {
    fitted_geometry(region, candidate.corners, candidate.fit_error, candidate.contrast,
        AZTEC_ORIGIN, image);
}

/// Materialize an observed MaxiCode body without payload sampling or correction.
pub(super) fn maxicode_geometry(region: &RefCell<CNNRegion>, candidate: MaxiCodeCandidate,
    image: MatrixImage<'_>) {
    fitted_geometry(region, candidate.corners, candidate.fit_error, candidate.contrast,
        MAXICODE_ORIGIN, image);
}

/// Materialize an observed DataBar primary or associated full body.
pub(super) fn databar_geometry(region: &RefCell<CNNRegion>, candidate: &DataBarCandidate,
    image: MatrixImage<'_>) {
    fitted_geometry(region, candidate.corners, candidate.fit_error(), candidate.contrast(),
        DATABAR_ORIGIN, image);
}

/// Materialize observed DotCode lattice geometry without decoding any codewords.
pub(super) fn dotcode_geometry(region: &RefCell<CNNRegion>, candidate: DotCodeCandidate,
    image: MatrixImage<'_>) {
    fitted_geometry(region, candidate.corners, candidate.fit_error, candidate.contrast,
        DOTCODE_ORIGIN, image);
    region.borrow_mut().matrix_polarity = if candidate.inverted() { -1 } else { 1 };
}

/// Materialize Han Xin finder/structure-supported geometry without decoding payload.
pub(super) fn han_xin_geometry(region: &RefCell<CNNRegion>, candidate: HanXinCandidate,
    image: MatrixImage<'_>) {
    fitted_geometry(region, candidate.corners, candidate.fit_error, candidate.contrast,
        HAN_XIN_ORIGIN, image);
    region.borrow_mut().matrix_polarity = if candidate.inverted() { -1 } else { 1 };
}

fn fitted_geometry(region: &RefCell<CNNRegion>, corners: [f64; 8], fit_error: f64,
    contrast: f64, origin: i64, image: MatrixImage<'_>) {
    let raw = corners.map(|coordinate| coordinate / 320.);
    assert!(barry_core__cnn_finalize(region, &raw, 1., 1., 0., 0.,
        image.width, image.height, true), "invalid fitted geometry for matrix origin {origin}");
    let mut region = region.borrow_mut();
    region.support = 1;
    region.score = 1. / (1. + fit_error);
    region.specialist = 0;
    region.quality = fit_error;
    region.matrix_origin = origin;
    region.matrix_contrast = contrast;
    region.matrix_error = fit_error;
}

/// Divide remaining original-clock time among positive source opportunities.
/// Unlimited calls remain unlimited; this value controls admission, not expiry.
pub(super) fn matrix_admit_until(started: f64, deadline: f64, opportunities: i64) -> f64 {
    if deadline == f64::INFINITY { deadline }
    else { started + (deadline - started) / opportunities as f64 }
}

/// Cumulative first-admission cutoff for a one-based job among `jobs` candidates
/// and `pending` other services. Expired/unlimited calls retain their deadline.
fn decode_admit_until(started: f64, deadline: f64, job: i64, jobs: i64, pending: i64) -> f64 {
    if deadline.is_finite() && started < deadline {
        deadline.min(started + (deadline - started) * job as f64 / (jobs * (pending + 1)) as f64)
    } else { deadline }
}

/// Copyable geometry/measurement transport with no source-pool references.
#[derive(Clone, Copy, Debug)]
struct Candidate {
    corners: [f64; 8],
    bounds: [i64; 4],
    angle: f64,
    support: i64,
    score: f64,
    specialist: i64,
    quality: f64,
    size: i64,
    qr_subtypes: crate::QrSubtypeSet,
    origin: i64,
    rows: i64,
    columns: i64,
    polarity: i64,
    threshold: f64,
    contrast: f64,
    error: f64,
}
impl Candidate {
    const EMPTY: Self = Self { corners: [0.; 8], bounds: [0; 4], angle: 0.,
        support: 0, score: 0., specialist: 0, quality: 0., size: 0, origin: 0, rows: 0,
        columns: 0, polarity: 0, threshold: 127.5, contrast: 0., error: 0.,
        qr_subtypes: crate::QrSubtypeSet::EMPTY };
    /// Snapshot a source region while its originating pool is borrowed locally.
    fn capture(region: &CNNRegion) -> Self {
        Self { corners: std::array::from_fn(|i| region.corners[i]),
            bounds: [region.left, region.top, region.right, region.bottom],
            angle: region.angle, support: region.support, score: region.score,
            specialist: region.specialist, quality: region.quality,
            size: region.matrix_size, origin: region.matrix_origin,
            qr_subtypes: region.qr_subtypes,
            rows: region.matrix_rows, columns: region.matrix_columns,
            polarity: region.matrix_polarity, threshold: region.matrix_threshold,
            contrast: region.matrix_contrast, error: region.matrix_error }
    }
    /// Restore geometry into a destination pool's existing record; family routing
    /// sets the DM tag but does not validate or decode the transported proposal.
    fn materialize(self, region: &mut CNNRegion, family: usize) {
        region.corners[..8].copy_from_slice(&self.corners);
        [region.left, region.top, region.right, region.bottom] = self.bounds;
        region.angle = self.angle;
        region.support = self.support;
        region.score = self.score;
        region.specialist = self.specialist;
        region.quality = self.quality;
        region.matrix_family = if family == 0 { 1 } else { 0 };
        region.matrix_size = self.size;
        region.qr_subtypes = self.qr_subtypes;
        region.matrix_origin = self.origin;
        region.matrix_rows = self.rows;
        region.matrix_columns = self.columns;
        region.matrix_polarity = self.polarity;
        region.matrix_threshold = self.threshold;
        region.matrix_contrast = self.contrast;
        region.matrix_error = self.error;
    }
}

/// Actor mailbox lifecycle: idle, one admitted source/decode quantum, then one
/// finished output held until the coordinator acknowledges it.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Work { Idle, Source, SourceFinished, Decode, DecodeFinished }

/// Exclusive family-local frontend, paused while its retained candidates decode.
enum Source {
    Dm(Box<DataMatrixFrontend>),
    Qr(Box<QRFrontend>),
    Pdf(Box<Pdf417Frontend>),
    Aztec { frontend: Box<AztecFrontend>, region: RegionId },
    MaxiCode { frontend: Box<MaxiCodeFrontend>, region: RegionId },
    DataBar { frontend: DataBarFrontend, region: RegionId },
    DotCode { frontend: Box<DotCodeFrontend>, region: RegionId },
    HanXin { frontend: Box<HanXinFrontend>, region: RegionId },
}

/// Bounded snapshot of canonical QR models used only by generic QR assembly.
struct KnownModels {
    corners: [f64; CAPACITY * 8],
    identities: [QrSourceIdentity; CAPACITY],
    warps: [f64; CAPACITY * 98],
    count: usize,
}
impl KnownModels {
    /// Compare the exact QR subsequence, including warps, with current owner
    /// records so a stale dependency cannot commit due to thread arrival order.
    fn matches_owner(&self, records: &RecordPool, owner: &RegionDecoderKernel) -> bool {
        let mut index = 0;
        for slot in 0..owner.count {
            let record = owner.slots.get(records, slot).borrow();
            if record.symbology != "QR_CODE" { continue; }
            if index == self.count || self.identities[index] != record.qr_identity()
                || self.corners[index * 8..(index + 1) * 8] != record.corners[..8]
                || self.warps[index * 98..(index + 1) * 98] != record.qr_warp[..98] {
                return false;
            }
            index += 1;
        }
        index == self.count
    }
}
/// Decoder scratch deliberately independent of the source frontend and its pool.
enum Decoder {
    Matrix { records: RecordPool, qr: Box<QRFrontend>, datamatrix: Box<DataMatrixFrontend>,
        region: RegionId, result: RefCell<MatrixJobResult>, known: Box<KnownModels> },
    Pdf(Box<Pdf417Decoder>),
    Aztec { decoder: Box<AztecDecoder>, corrections: Option<usize> },
    MaxiCode { decoder: Box<MaxiCodeDecoder>, accepted: bool },
    DataBar(Box<DataBarDecoder>),
    DotCode { decoder: Box<DotCodeDecoder>, accepted: bool },
    HanXin(Box<HanXinDecoder>),
}

/// One mutex-protected family actor with fixed candidate/admission banks.
///
/// `cursor` identifies the only output being decoded/retired; `count` is the
/// retained source prefix. Admission cutoffs survive replays, so changed QR
/// knowledge cannot buy a fresh time slice. No borrowed image is stored here.
struct Actor {
    records: RecordPool,
    source: Source,
    decoder: Decoder,
    client: Option<FrameClient>,
    candidates: Box<[Candidate; CAPACITY]>,
    count: usize,
    cursor: usize,
    source_done: bool,
    started: bool,
    stop: i64,
    work: Work,
    decode_status: Pdf417Status,
    round_done: bool,
    seed: Option<[f64; 8]>,
    opportunities: i64,
    decode_prepared: usize,
    decode_eligible: [bool; CAPACITY],
    decode_admitted: [bool; CAPACITY],
    decode_admissions: [f64; CAPACITY],
    decode_used_known: bool,
}
impl Actor {
    /// Allocate source and independent decode pools once for a valid family.
    fn new(family: usize) -> Self {
        let mut records = RecordPool::new();
        let source = match family {
            0 => Source::Dm(Box::new(DataMatrixFrontend::new(&mut records))),
            1 => Source::Qr(Box::new(QRFrontend::new(&mut records))),
            PDF => Source::Pdf(Box::new(Pdf417Frontend::new(&mut records))),
            AZTEC => Source::Aztec { frontend: Box::new(AztecFrontend::new()), region: records.region() },
            MAXICODE => Source::MaxiCode { frontend: Box::new(MaxiCodeFrontend::new()),
                region: records.region() },
            DATABAR => Source::DataBar { frontend: DataBarFrontend::new(), region: records.region() },
            DOTCODE => Source::DotCode { frontend: Box::new(DotCodeFrontend::new()),
                region: records.region() },
            HAN_XIN => Source::HanXin { frontend: Box::new(HanXinFrontend::new()),
                region: records.region() },
            _ => unreachable!(),
        };
        // A decoder has its own pool, not merely different indices in the
        // paused source's pool. Only Candidate primitives cross that boundary.
        let mut decoder_records = RecordPool::new();
        let decoder = match family {
            0 | 1 => {
                let qr = Box::new(QRFrontend::new(&mut decoder_records));
                let datamatrix = Box::new(DataMatrixFrontend::new(&mut decoder_records));
                let region = decoder_records.region();
                Decoder::Matrix { records: decoder_records, qr, datamatrix, region,
                    result: RefCell::new(MatrixJobResult::new()),
                    known: Box::new(KnownModels { corners: [0.; CAPACITY * 8],
                        identities: [QrSourceIdentity::EMPTY; CAPACITY], warps: [0.; CAPACITY * 98], count: 0 }) }
            }
            PDF => Decoder::Pdf(Box::new(Pdf417Decoder::new())),
            AZTEC => Decoder::Aztec { decoder: Box::new(AztecDecoder::new()), corrections: None },
            MAXICODE => Decoder::MaxiCode { decoder: Box::new(MaxiCodeDecoder::new()), accepted: false },
            DATABAR => Decoder::DataBar(Box::new(DataBarDecoder::new())),
            DOTCODE => Decoder::DotCode { decoder: Box::new(DotCodeDecoder::new()), accepted: false },
            HAN_XIN => Decoder::HanXin(Box::new(HanXinDecoder::new())),
            _ => unreachable!(),
        };
        Self { records, source, decoder, client: None,
            candidates: Box::new([Candidate::EMPTY; CAPACITY]), count: 0, cursor: 0,
            source_done: false, started: false, stop: 0, work: Work::Idle,
            decode_status: Pdf417Status::NotFound, round_done: false,
            seed: None, opportunities: 1, decode_prepared: 0,
            decode_eligible: [true; CAPACITY], decode_admitted: [false; CAPACITY],
            decode_admissions: [f64::INFINITY; CAPACITY],
            decode_used_known: false }
    }
    /// Reset logical frame state only after the actor is idle; retained buffers
    /// and pools are reused, and known-model/decode metadata cannot leak frames.
    fn reset(&mut self, selection: SymbologySelection) {
        assert_eq!(self.work, Work::Idle, "source reset before retirement");
        self.count = 0;
        self.cursor = 0;
        self.source_done = false;
        self.started = false;
        self.stop = 0;
        self.round_done = false;
        self.seed = None;
        self.opportunities = 1;
        self.decode_prepared = 0;
        self.decode_eligible.fill(true);
        self.decode_admitted.fill(false);
        self.decode_admissions.fill(f64::INFINITY);
        self.decode_used_known = false;
        match &mut self.source {
            Source::Pdf(pdf) => pdf.set_subtypes(selection.active_pdf417()),
            Source::Aztec { frontend, .. } => frontend.reset(),
            Source::MaxiCode { frontend, .. } => frontend.reset(),
            Source::DataBar { frontend, .. } => {
                frontend.reset();
                frontend.set_subtypes(selection.active_databar());
            }
            Source::DotCode { frontend, .. } => frontend.reset(),
            Source::HanXin { frontend, .. } => frontend.reset(),
            Source::Qr(qr) => qr.set_subtypes(selection.active_qr()),
            Source::Dm(_) => {}
        }
        match &mut self.decoder {
            Decoder::Matrix { result, qr, known, .. } => {
                result.get_mut().reset();
                qr.clear_known_sources();
                qr.set_subtypes(selection.active_qr());
                known.count = 0;
            }
            Decoder::Pdf(pdf) => pdf.set_subtypes(selection.active_pdf417()),
            Decoder::Aztec { corrections, .. } => *corrections = None,
            Decoder::MaxiCode { accepted, .. } => *accepted = false,
            Decoder::DataBar(decoder) => {
                decoder.reset();
                decoder.set_options(selection.active_databar(), selection.databar_read_linked_component);
            }
            Decoder::DotCode { decoder, accepted } => { decoder.reset(); *accepted = false; }
            Decoder::HanXin(decoder) => decoder.reset(),
        }
    }
    /// Advance one family opportunity under the original public deadline.
    /// Publish snapshots without moving record owners; source capacity exhaustion
    /// becomes bounded work exhaustion, distinct from the caller's output cap.
    fn advance_source(&mut self, image: MatrixImage<'_>, deadline: f64, admit_until: f64) {
        let _interval = self.client.as_ref().expect("unbound source actor").localization_scope();
        // The original QR/DM opportunity is a share of this same deadline,
        // not a new clock or a fixed time slice. PDF retains its original full
        // deadline and its existing bounded frontend quantum.
        match &mut self.source {
            Source::Dm(dm) => {
                if !self.started { dm.start_locate(image.pixels, image.width, image.height,
                    image.stride, deadline, SOURCE_LIMIT as i64, admit_until); }
                let previous_count = dm.count;
                while !self.source_done && dm.count == previous_count && perf_counter() < admit_until {
                    self.source_done = dm.advance_locate(&self.records, image.pixels, image.width,
                        image.height, image.stride, deadline, admit_until);
                }
                self.stop = if dm.stop_code == 2 { 3 } else { dm.stop_code };
                self.count = dm.count as usize;
                for index in self.cursor..self.count {
                    self.candidates[index] = Candidate::capture(&dm.regions.get(&self.records, index as i64).borrow());
                }
            }
            Source::Qr(qr) => {
                if !self.started { qr.start_locate(image.pixels, image.width, image.height,
                    image.stride, deadline, SOURCE_LIMIT as i64, admit_until); }
                self.source_done = qr.advance_locate(&self.records, image.pixels, image.width,
                    image.height, image.stride, deadline, admit_until);
                self.stop = qr.stop_code;
                self.count = qr.count as usize;
                for index in self.cursor..self.count {
                    self.candidates[index] = Candidate::capture(&qr.regions.get(&self.records, index as i64).borrow());
                }
            }
            Source::Pdf(pdf) => {
                if !self.started { pdf.start_locate(deadline, SOURCE_LIMIT); }
                if let Some(seed) = self.seed.take() {
                    pdf.probe_region(&self.records, image, &seed, deadline);
                    self.source_done = pdf.complete || pdf.stop_code != 0;
                } else {
                    self.source_done = pdf.advance_locate(&self.records, image, deadline, deadline);
                }
                self.stop = if pdf.stop_code == 2 { 3 } else { pdf.stop_code };
                self.count = pdf.count;
                for index in self.cursor..self.count {
                    self.candidates[index] = Candidate::capture(&pdf.regions.get(&self.records, index as i64).borrow());
                }
            }
            Source::Aztec { frontend, region } => {
                let progress = frontend.advance(image, deadline, admit_until);
                (self.source_done, self.stop) = aztec_source_status(progress);
                let geometry = region.get(&self.records);
                for index in self.count..frontend.count() {
                    aztec_geometry(geometry, frontend.candidate(index), image);
                    self.candidates[index] = Candidate::capture(&geometry.borrow());
                }
                self.count = frontend.count();
            }
            Source::MaxiCode { frontend, region } => {
                let progress = frontend.advance(image, deadline, admit_until);
                (self.source_done, self.stop) = maxicode_source_status(progress);
                let geometry = region.get(&self.records);
                for index in self.count..frontend.count() {
                    maxicode_geometry(geometry, frontend.candidate(index), image);
                    self.candidates[index] = Candidate::capture(&geometry.borrow());
                }
                self.count = frontend.count();
            }
            Source::DataBar { frontend, region } => {
                (self.source_done, self.stop) = databar_source_status(frontend.advance(image, deadline, admit_until));
                let geometry = region.get(&self.records);
                for index in self.count..frontend.count() {
                    databar_geometry(geometry, frontend.candidate(index), image);
                    self.candidates[index] = Candidate::capture(&geometry.borrow());
                }
                self.count = frontend.count();
            }
            Source::DotCode { frontend, region } => {
                (self.source_done, self.stop) = dotcode_source_status(frontend.advance(image, deadline, admit_until));
                let geometry = region.get(&self.records);
                let count = frontend.count();
                for index in self.count..count {
                    dotcode_geometry(geometry, frontend.candidate(index), image);
                    self.candidates[index] = Candidate::capture(&geometry.borrow());
                }
                self.count = count;
            }
            Source::HanXin { frontend, region } => {
                (self.source_done, self.stop) = han_xin_source_status(frontend.advance(image, deadline, admit_until));
                let geometry = region.get(&self.records);
                let count = frontend.count();
                for index in self.count..count {
                    han_xin_geometry(geometry, frontend.candidate(index), image);
                    self.candidates[index] = Candidate::capture(&geometry.borrow());
                }
                self.count = count;
            }
        }
        self.started = true;
    }
    /// Apply owner admission before dispatch, then assign first cutoffs only to
    /// newly eligible jobs. Snapshot QR models only when actual work is admitted.
    fn prepare_decode(&mut self, owner_records: &RecordPool, owner: &mut RegionDecoderKernel,
        image: MatrixImage<'_>, deadline: f64, pending: i64) {
        let family = match &self.source {
            Source::Dm(_) => 0, Source::Qr(_) => 1,
            _ => return,
        };
        let Decoder::Matrix { records, region, known, .. } = &mut self.decoder else { unreachable!() };
        let first = self.decode_prepared.max(self.cursor);
        let mut jobs = 0;
        for index in first..self.count {
            self.candidates[index].materialize(&mut region.get(records).borrow_mut(), family);
            self.decode_eligible[index] = owner.matrix_region_admitted(owner_records, image,
                region.get(records), 0, 0, deadline);
            jobs += i64::from(!self.decode_admitted[index] && self.decode_eligible[index]);
        }
        if jobs != 0 {
            known.count = RegionDecoderKernel::copy_known_qr_sources(owner_records, owner.slots,
                owner.count, &mut known.corners, &mut known.identities, &mut known.warps) as usize;
        }
        let started = perf_counter();
        let mut job = 0;
        for index in first..self.count {
            if self.decode_admitted[index] || !self.decode_eligible[index] { continue; }
            job += 1;
            self.decode_admissions[index] = decode_admit_until(started, deadline, job, jobs, pending);
            self.decode_admitted[index] = true;
        }
        self.decode_prepared = self.count;
    }
    /// Execute one retained candidate into actor-retained output, using its original
    /// admission cutoff and exact requested formats. No owner records are touched.
    fn decode(&mut self, image: MatrixImage<'_>, deadline: f64, requested: SymbologySet) {
        assert!(self.cursor < self.count, "decoding unpublished source candidate");
        self.decode_admitted[self.cursor] = true;
        let candidate = &self.candidates[self.cursor];
        match (&self.source, &mut self.decoder) {
            (Source::Pdf(source), Decoder::Pdf(pdf)) => {
                self.decode_status = pdf.decode_candidate(image, &source.candidates()[self.cursor], deadline);
            }
            (Source::Aztec { frontend, .. }, Decoder::Aztec { decoder, corrections }) => {
                *corrections = decoder.decode(image, frontend.candidate(self.cursor), deadline);
            }
            (Source::MaxiCode { frontend, .. }, Decoder::MaxiCode { decoder, accepted }) => {
                *accepted = decoder.decode(image, frontend.candidate(self.cursor), deadline).is_some();
            }
            (Source::DataBar { frontend, .. }, Decoder::DataBar(decoder)) => {
                decoder.decode(image, frontend.candidate(self.cursor), deadline);
            }
            (Source::DotCode { frontend, .. }, Decoder::DotCode { decoder, accepted }) => {
                *accepted = decoder.decode(image, frontend.candidate(self.cursor), deadline).is_some();
            }
            (Source::HanXin { frontend, .. }, Decoder::HanXin(decoder)) => {
                decoder.decode(image, frontend.candidate(self.cursor), deadline);
            }
            (Source::Dm(_) | Source::Qr(_),
                Decoder::Matrix { records, qr, datamatrix, region, result, known }) => {
                let family = usize::from(matches!(&self.source, Source::Qr(_)));
                candidate.materialize(&mut region.get(records).borrow_mut(), family);
                qr.prepare_known_sources(records, &known.corners, &known.identities,
                    &known.warps, known.count as i64);
                qr.known_source_dependency = false;
                result.get_mut().execute(records, qr, datamatrix, &region.get(records).borrow(),
                    image.pixels, image.width, image.height, image.stride,
                    if family == 0 { 1 } else { 0 }, deadline,
                    self.decode_admissions[self.cursor], requested);
                self.decode_used_known = qr.known_source_dependency;
                qr.clear_known_sources();
            }
            _ => panic!("source/decoder family ownership mismatch"),
        }
    }
    /// Decoder work may finish before its earlier logical prefix. Recheck the
    /// original owner predicates at retirement, not at OS-dependent completion.
    /// Only a generic QR assembly consumes the known-model snapshot; a direct
    /// accepted grid remains a finished independent partial even after clock expiry.
    fn revalidate_decode(&mut self, owner_records: &RecordPool, owner: &mut RegionDecoderKernel,
        image: MatrixImage<'_>, deadline: f64, pending: i64, allow_redo: bool) -> bool {
        let family = match &self.source {
            Source::Dm(_) => 0, Source::Qr(_) => 1,
            _ => return true,
        };
        // A provisional skip had no admitted job and therefore no old share to
        // reuse. Admit newly eligible remaining slots now, with the same
        // remaining-original-deadline formula as every other first admission.
        let first_admission = !self.decode_admitted[self.cursor] && allow_redo && perf_counter() < deadline;
        if first_admission {
            self.decode_prepared = self.cursor;
            self.prepare_decode(owner_records, owner, image, deadline, pending);
        }
        let Decoder::Matrix { records, region, result, known, .. } = &mut self.decoder else { unreachable!() };
        self.candidates[self.cursor].materialize(&mut region.get(records).borrow_mut(), family);
        let eligible = if first_admission { self.decode_eligible[self.cursor] } else {
            owner.matrix_region_admitted(owner_records, image, region.get(records), 0, 0, deadline)
        };
        if !eligible {
            result.get_mut().reset();
            result.get_mut().complete = true;
            self.decode_eligible[self.cursor] = false;
            return true;
        }
        let models_current = (!self.decode_used_known && self.decode_eligible[self.cursor])
            || known.matches_owner(owner_records, owner);
        let changed_models = self.decode_used_known && !models_current;
        if !first_admission && self.decode_eligible[self.cursor] && !changed_models { return true; }
        result.get_mut().reset();
        let now = perf_counter();
        if !allow_redo || now >= deadline {
            // A stale provisional output is not a finished canonical result.
            // Final drain never starts another borrowed image reader.
            if now >= deadline { result.get_mut().stop_code = 1; }
            return true;
        }
        if now >= self.decode_admissions[self.cursor] {
            result.get_mut().complete = true;
            result.get_mut().stop_code = 3;
            return true;
        }
        if !models_current {
            known.count = RegionDecoderKernel::copy_known_qr_sources(owner_records, owner.slots,
                owner.count, &mut known.corners, &mut known.identities, &mut known.warps) as usize;
        }
        self.decode_eligible[self.cursor] = true;
        self.decode_used_known = false;
        self.work = Work::Idle;
        false
    }
}
impl FrameTask for Actor {
    /// Execute the previously claimed mailbox quantum and retain its finished tag
    /// until coordinator acknowledgement; claiming an idle/finished actor panics.
    fn run(&mut self, image: MatrixImage<'_>, deadline: f64, requested: SymbologySet) {
        match self.work {
            Work::Source => {
                let admit_until = matrix_admit_until(perf_counter(), deadline, self.opportunities);
                self.advance_source(image, deadline, admit_until);
                self.work = Work::SourceFinished;
            }
            Work::Decode => { self.decode(image, deadline, requested); self.work = Work::DecodeFinished; }
            _ => panic!("source actor claimed without an admitted quantum"),
        }
    }
}

/// Coordinator-retained family mailboxes, prefix watermarks, and bounded PDF seeds.
///
/// Dispatch may finish out of order, but `frontier` and each round's watermarks
/// define visibility/commit order. `active` is logical scheduling state, not
/// proof that all borrowed readers have drained.
pub(crate) struct SourceActors {
    actors: [Option<Arc<Mutex<Actor>>>; FAMILIES],
    client: Option<FrameClient>,
    enabled: [bool; FAMILIES],
    published: [usize; FAMILIES],
    source_done: [bool; FAMILIES],
    stops: [i64; FAMILIES],
    visible: [usize; FAMILIES],
    watermarks: [Option<usize>; FAMILIES],
    round: u64,
    frontier: usize,
    active: bool,
    mode: FrameMode,
    seeds: [Option<[f64; 8]>; CAPACITY],
}
impl std::fmt::Debug for SourceActors {
    /// Report coordination cursors without locking or exposing private scratch.
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("SourceActors").field("round", &self.round)
            .field("published", &self.published).field("active", &self.active).finish()
    }
}
impl SourceActors {
    /// Construct each maintained family actor once; per-call sets govern admission.
    pub(crate) fn new() -> Self {
        Self { actors: std::array::from_fn(|family|
            Some(Arc::new(Mutex::new(Actor::new(family))))), client: None,
            enabled: [false; FAMILIES], published: [0; FAMILIES], round: 0,
            source_done: [true; FAMILIES], stops: [0; FAMILIES],
            visible: [0; FAMILIES], watermarks: [None; FAMILIES],
            frontier: 0, active: false, mode: FrameMode::Localize, seeds: [None; CAPACITY] }
    }
    /// Bind every actor to the same execution owner exactly once; rebinding panics.
    pub(crate) fn attach(&mut self, client: FrameClient) {
        assert!(self.client.is_none(), "source actors bound twice");
        for actor in self.actors.iter().flatten() { actor.lock().expect("poisoned source actor").client = Some(client.clone()); }
        self.client = Some(client);
    }
    /// Whether an execution owner has been bound, not whether a frame is active.
    pub(crate) fn attached(&self) -> bool { self.client.is_some() }
    /// Optional accounting guard for localization intervals on the bound owner.
    pub(crate) fn localization_scope(&self) -> Option<crate::execution::LocalizationScope> {
        self.client.as_ref().map(FrameClient::localization_scope)
    }
    /// Forget prior logical publication after retirement; asserts no live actor
    /// work so an empty format selection cannot expose stale geometry.
    pub(crate) fn clear(&mut self) {
        assert!(!self.active, "source selection reset before frame retirement");
        self.enabled = [false; FAMILIES];
        self.source_done = [true; FAMILIES];
        self.stops = [0; FAMILIES];
        self.published = [0; FAMILIES];
        self.visible = [0; FAMILIES];
        self.watermarks = [None; FAMILIES];
        self.seeds.fill(None);
        self.frontier = 0;
        self.round = 0;
        for actor in self.actors.iter().flatten() {
            let mut state = actor.lock().expect("poisoned source actor");
            assert_eq!(state.work, Work::Idle, "live source reader during selection reset");
            state.count = 0;
            state.cursor = 0;
        }
    }
    /// Begin a requested-format frame without replacing actor allocations.
    /// Supplied-region decoding never activates whole-image source frontends.
    pub(crate) fn begin(&mut self, mode: FrameMode, selection: SymbologySelection) {
        if !self.attached() { return; }
        assert!(!self.active, "source frame reused before retirement");
        let requested = selection.effective_families();
        self.enabled = [requested.has_datamatrix(), requested.has_qr(),
            requested.has_pdf417() && self.actors[PDF].is_some(), requested.has_aztec(),
            requested.has_maxicode(), requested.has_databar(), requested.has_dotcode(),
            requested.has_han_xin()];
        self.source_done = self.enabled.map(|enabled| !enabled);
        self.stops = [0; FAMILIES];
        self.published = [0; FAMILIES];
        self.visible = [0; FAMILIES];
        self.watermarks = [None; FAMILIES];
        self.seeds.fill(None);
        self.round = 0;
        self.frontier = 0;
        self.mode = mode;
        self.active = mode != FrameMode::DecodeRegions && self.enabled.iter().any(|&enabled| enabled);
        for actor in self.actors.iter().flatten() {
            let mut state = actor.lock().expect("poisoned source actor");
            state.reset(selection);
            if let Source::DataBar { frontend, .. } = &mut state.source {
                frontend.retain_unpaired_evidence(mode == FrameMode::Localize
                    && requested.has_databar() && requested.has_linear());
            }
        }
    }
    /// Queue a unique learned quadrilateral as a PDF417 probe in fixed storage.
    /// Disabled PDF work is ignored; exceeding the bounded seed bank panics.
    pub(crate) fn seed_pdf417(&mut self, corners: [f64; 8]) {
        if !self.enabled[2] { return; }
        if self.seeds.iter().flatten().any(|seed| *seed == corners) { return; }
        let slot = self.seeds.iter_mut().find(|seed| seed.is_none())
            .expect("learned producer exceeded bounded pending seed slots");
        *slot = Some(corners);
        self.active = true;
        self.source_done[2] = false;
    }
    /// Whether learned PDF probes remain queued rather than dispatched.
    pub(crate) fn has_pending_seeds(&self) -> bool {
        self.seeds.iter().any(Option::is_some)
    }
    /// Publish one idle mailbox to the bounded execution queue. A rejected submit
    /// restores idle state; queue pressure does not consume or discard a candidate.
    fn schedule(&self, family: usize, work: Work) -> bool {
        let actor = self.actors[family].as_ref().expect("missing enabled source");
        let mut state = actor.lock().expect("poisoned source actor");
        assert_eq!(state.work, Work::Idle);
        state.work = work;
        drop(state);
        let task: FrameTaskHandle = actor.clone();
        if self.client.as_ref().expect("unbound source actors").submit(task,
            if work == Work::Decode { FramePriority::ReadyDecode } else { FramePriority::Source }) { true }
        else { actor.lock().expect("poisoned source actor").work = Work::Idle; false }
    }
    /// Advance scheduling without waiting for all localizers. Returns a reachable
    /// actor-retained decoder output (family), or None after one bounded scheduling turn.
    pub(crate) fn advance(&mut self, linear_pending: bool, reserve_linear_work: bool,
        mut owner: Option<(&RecordPool, &mut RegionDecoderKernel, MatrixImage<'_>, f64)>) -> Option<usize> {
        if !self.active { return None; }
        // Close completed watermarks before admitting anything else. In
        // particular, a reachable independent result never waits for a newly stolen
        // speculative quantum; an open earlier watermark still cannot be skipped.
        for family in 0..FAMILIES {
            if !self.enabled[family] { continue; }
            let mut state = match self.actors[family].as_ref().unwrap().try_lock() {
                Ok(state) => state, Err(TryLockError::WouldBlock) => continue,
                Err(TryLockError::Poisoned(_)) => panic!("poisoned source actor"),
            };
            if state.work == Work::SourceFinished {
                self.watermarks[family] = Some(state.count);
                self.source_done[family] = state.source_done
                    && (family != 2 || !self.seeds.iter().any(Option::is_some));
                self.stops[family] = state.stop;
                state.work = Work::Idle;
                if self.mode == FrameMode::Localize { state.cursor = state.count; }
                if state.cursor == state.count { state.round_done = true; }
            } else if state.work == Work::Idle && state.source_done && state.cursor == state.count
                && (family != 2 || !self.has_pending_seeds()) {
                state.round_done = true;
                self.watermarks[family] = Some(state.count);
            }
        }
        for family in 0..FAMILIES {
            if !self.enabled[family] { continue; }
            let Some(count) = self.watermarks[family] else { break; };
            self.visible[family] = count;
        }
        while self.frontier < FAMILIES {
            let family = self.frontier;
            if !self.enabled[family] { self.frontier += 1; continue; }
            let mut state = match self.actors[family].as_ref().unwrap().try_lock() {
                Ok(state) => state, Err(TryLockError::WouldBlock) => break,
                Err(TryLockError::Poisoned(_)) => panic!("poisoned source actor"),
            };
            if state.work == Work::DecodeFinished {
                if family >= PDF { return Some(family); }
                let (records, decoder, image, deadline) = owner.as_mut()
                    .expect("source result retirement requires owner admission");
                let pending = self.decode_pending(linear_pending);
                if state.revalidate_decode(records, decoder, *image, *deadline, pending, true) {
                    return Some(family);
                }
                break;
            }
            if !state.round_done { break; }
            self.frontier += 1;
        }
        if self.frontier == FAMILIES {
            let mut finished = true;
            for (family, actor) in self.actors.iter().enumerate() {
                if !self.enabled[family] { continue; }
                let mut state = actor.as_ref().unwrap().lock().expect("poisoned source actor");
                finished &= state.source_done;
                state.round_done = false;
            }
            self.round += 1;
            self.frontier = 0;
            self.watermarks = [None; FAMILIES];
            self.active = !finished || self.has_pending_seeds();
            return None;
        }
        // Publish every ready decoder before any speculative source. The
        // owner's original eligibility and canonical QR models are snapshotted
        // while the actor is idle; only copied primitives cross the dispatch.
        for work in [Work::Decode, Work::Source] {
            for family in 0..FAMILIES {
                if !self.enabled[family] { continue; }
                let mut state = match self.actors[family].as_ref().unwrap().try_lock() {
                    Ok(state) => state, Err(TryLockError::WouldBlock) => continue,
                    Err(TryLockError::Poisoned(_)) => panic!("poisoned source actor"),
                };
                if state.work != Work::Idle || state.round_done { continue; }
                if work == Work::Decode {
                    if state.cursor == state.count { continue; }
                    if family < PDF && state.decode_prepared < state.count {
                        let (records, decoder, image, deadline) = owner.as_mut()
                            .expect("matrix source decode requires owner admission");
                        let pending = self.decode_pending(linear_pending);
                        state.prepare_decode(records, decoder, *image, *deadline, pending);
                    }
                    if !state.decode_eligible[state.cursor] {
                        let Decoder::Matrix { result, .. } = &mut state.decoder else { unreachable!() };
                        result.get_mut().reset();
                        result.get_mut().complete = true;
                        state.work = Work::DecodeFinished;
                        state.decode_used_known = false;
                        continue;
                    }
                } else {
                    if state.cursor != state.count { continue; }
                    if family == 2 {
                        if let Some(seed) = self.seeds.iter_mut().find(|seed| seed.is_some()) {
                            state.seed = seed.take();
                            state.source_done = false;
                            self.source_done[family] = false;
                        }
                    }
                    if state.source_done { continue; }
                    state.opportunities = 1 + i64::from(linear_pending)
                        + (self.pending_source_opportunities() - i64::from(family != PDF)).max(0)
                        + i64::from(reserve_linear_work);
                }
                drop(state);
                if !self.schedule(family, work) { return None; }
            }
        }
        None
    }
    /// Count remaining competing services for matrix decode admission, including
    /// its baseline later opportunity and enabled unfinished source work.
    fn decode_pending(&self, linear_pending: bool) -> i64 {
        1 + i64::from(linear_pending)
            + self.pending_source_opportunities()
    }
    fn pending_source_opportunities(&self) -> i64 {
        i64::from(!self.source_done[0]) + i64::from(!self.source_done[1])
            + i64::from(!self.source_done[AZTEC])
            + i64::from(!self.source_done[MAXICODE])
            + i64::from(!self.source_done[DATABAR])
            + i64::from(!self.source_done[DOTCODE])
            + i64::from(!self.source_done[HAN_XIN])
    }
    /// Cooperatively execute available bound-owner work when no output is ready.
    pub(crate) fn drive(&self) { self.client.as_ref().expect("unbound source actors").drive(); }
    /// Drive only ready-priority work; report whether such progress was possible.
    pub(crate) fn drive_ready(&self) -> bool {
        self.client.as_ref().expect("unbound source actors").drive_ready()
    }
    /// Whether logical rounds are exhausted; callers must still drain readers.
    pub(crate) fn finished(&self) -> bool { !self.active }
    /// Inspect the DataBar actor's frame-local fragment bank without copying it.
    pub(crate) fn any_incomplete_databar(&self, predicate: impl FnMut(&DataBarConstituents) -> bool) -> bool {
        if !self.enabled[DATABAR] || self.mode != FrameMode::Localize { return false; }
        let state = self.actors[DATABAR].as_ref().expect("enabled DataBar source")
            .lock().expect("poisoned source actor");
        let Source::DataBar { frontend, .. } = &state.source else { unreachable!() };
        frontend.incomplete_rows().iter().any(predicate)
    }
    /// Materialize only newly visible canonical-prefix geometry into owner slots.
    /// Busy actors are retried later; copied proposals are not accepted payloads.
    pub(crate) fn publish(&mut self, records: &RecordPool, slots: [Option<RegionSlots>; FAMILIES],
        constituents: &mut [DataBarConstituents; CAPACITY]) -> [usize; FAMILIES] {
        for family in 0..FAMILIES {
            if !self.enabled[family] { continue; }
            let actor = self.actors[family].as_ref().unwrap();
            let state = match actor.try_lock() { Ok(state) => state,
                Err(TryLockError::WouldBlock) => continue,
                Err(TryLockError::Poisoned(_)) => panic!("poisoned source actor"), };
            let regions = slots[family].expect("missing source destination slots");
            for index in self.published[family]..self.visible[family] {
                state.candidates[index].materialize(&mut regions.get(records, index as i64).borrow_mut(), family);
                if let Source::DataBar { frontend, .. } = &state.source {
                    constituents[index] = frontend.candidate(index).constituents();
                }
            }
            self.published[family] = self.visible[family];
        }
        self.published
    }
    /// Copy the published PDF candidate prefix, including its decoder-specific
    /// geometry, only while the actor is idle enough to lock without waiting.
    pub(crate) fn copy_pdf_candidates(&self, target: &mut Pdf417Frontend) {
        if !self.enabled[2] || target.count == self.published[2] { return; }
        let state = match self.actors[2].as_ref().unwrap().try_lock() {
            Ok(state) => state, Err(TryLockError::WouldBlock) => return,
            Err(TryLockError::Poisoned(_)) => panic!("poisoned source actor"),
        };
        let Source::Pdf(source) = &state.source else { unreachable!() };
        target.copy_published_candidates(&source.candidates()[..self.published[2]]);
    }
    /// Retire exactly the frontier's finished output into canonical owner records.
    /// Family-specific commit performs payload dedup/cap enforcement. Even a
    /// rejected candidate advances its cursor; borrowed scratch never escapes.
    pub(crate) fn commit(&mut self, family: usize, records: &RecordPool, decoder: &mut RegionDecoderKernel,
        image: MatrixImage<'_>, max_records: i64) {
        assert_eq!(family, self.frontier, "source result bypassed logical prefix");
        let mut state = self.actors[family].as_ref().unwrap().lock().expect("poisoned source actor");
        assert_eq!(state.work, Work::DecodeFinished);
        let earlier_stop = decoder.stop_code;
        match &state.decoder {
            Decoder::Pdf(pdf) => match state.decode_status {
                Pdf417Status::Accepted => {
                    let candidate = pdf.sampled_candidate().expect("missing accepted PDF source geometry");
                    let text = std::str::from_utf8(&pdf.text[..pdf.text_len]).expect("invalid PDF source UTF8");
                    decoder.commit_source_pdf417(records, candidate, &pdf.result, text,
                        image.width, image.height, max_records);
                }
                Pdf417Status::Deadline => { decoder.stop_code = 1; decoder.complete = false; }
                Pdf417Status::WorkLimit => { decoder.stop_code = 3; decoder.complete = false; }
                Pdf417Status::NotFound => {}
            },
            Decoder::Aztec { decoder: aztec, corrections } => {
                if let Some(corrections) = *corrections {
                    let Source::Aztec { frontend, .. } = &state.source else { unreachable!() };
                    decoder.commit_source_aztec(records, image, frontend.candidate(state.cursor),
                        &aztec.grid.payload, corrections, max_records);
                }
            }
            Decoder::MaxiCode { decoder: maxicode, accepted } => {
                if *accepted {
                    let Source::MaxiCode { frontend, .. } = &state.source else { unreachable!() };
                    decoder.commit_source_maxicode(records, image, frontend.candidate(state.cursor),
                        &maxicode.grid.result, &maxicode.text, max_records);
                }
            }
            Decoder::DataBar(databar) => {
                if let Some(result) = databar.result() {
                    decoder.commit_source_databar(records, image, result, max_records);
                }
            }
            Decoder::DotCode { decoder: dotcode, accepted } => {
                if *accepted {
                    let Source::DotCode { frontend, .. } = &state.source else { unreachable!() };
                    let fit_error = frontend.candidate(state.cursor).fit_error;
                    decoder.commit_source_dotcode(records, image, &dotcode.corners, fit_error,
                        &dotcode.grid.result, &dotcode.text, max_records);
                }
            }
            Decoder::HanXin(han_xin) => {
                if han_xin.result.symbol.is_some() {
                    let Source::HanXin { frontend, .. } = &state.source else { unreachable!() };
                    decoder.commit_source_han_xin(records, image, frontend.candidate(state.cursor),
                        &han_xin.result, &han_xin.text, max_records);
                }
            }
            Decoder::Matrix { result, .. } =>
                decoder.commit_source_matrix(records, result, &state.candidates[state.cursor].corners,
                    image.width, image.height, max_records),
        }
        decoder.stop_code = merge_recognition_stops(earlier_stop, decoder.stop_code);
        decoder.complete = decoder.stop_code == 0;
        state.cursor += 1;
        state.work = Work::Idle;
        if state.cursor == state.count { state.round_done = true; }
    }
    /// Acknowledge every borrowed image reader, then expose completed geometry and
    /// status. Does not start decoding or declare those proposals successful.
    pub(crate) fn drain_geometry(&mut self) {
        if let Some(client) = &self.client { client.drain(); }
        for family in 0..FAMILIES {
            if !self.enabled[family] { continue; }
            let state = self.actors[family].as_ref().unwrap()
                .lock().expect("poisoned source actor");
            self.visible[family] = state.count;
            self.source_done[family] = state.source_done;
            self.stops[family] = state.stop;
        }
    }
    /// Close cancelled watermarks after every borrowed reader acknowledges.
    /// Already finished outputs remain eligible in canonical family order; no
    /// unfinished candidate starts decoding during this finalization.
    pub(crate) fn drain_completed(&mut self, records: &RecordPool,
        decoder: &mut RegionDecoderKernel, image: MatrixImage<'_>, max_records: i64, deadline: f64) {
        self.drain_geometry();
        for family in 0..FAMILIES {
            if !self.enabled[family] { continue; }
            let mut state = self.actors[family].as_ref().unwrap().lock().expect("poisoned source actor");
            self.visible[family] = state.count;
            let finished = state.work == Work::DecodeFinished;
            if finished { state.revalidate_decode(records, decoder, image, deadline, 0, false); }
            drop(state);
            if finished {
                self.frontier = family;
                self.commit(family, records, decoder, image, max_records);
            }
        }
    }
    /// Return source exhaustion and stop code; disabled families are `(true, 0)`.
    pub(crate) fn status(&self, family: usize) -> (bool, i64) {
        if !self.enabled[family] { return (true, 0); }
        (self.source_done[family], self.stops[family])
    }
    /// Drain before resetting mailboxes/seeds for reuse. Cooperative cancellation
    /// may leave unclaimed tasks, but no borrowed reader remains after the drain.
    pub(crate) fn retire(&mut self) {
        if let Some(client) = &self.client { client.drain(); }
        // Root retirement can leave an unclaimed cooperative-cancelled task;
        // no borrowed reader remains and its private scratch is reusable.
        for actor in self.actors.iter().flatten() { actor.lock().expect("poisoned source actor").work = Work::Idle; }
        self.seeds.fill(None);
        self.active = false;
    }
}

#[cfg(test)]
#[path = "parallel_tests.rs"]
mod tests;

#[cfg(test)]
#[test]
fn late_source_admission_respects_selection_and_preserves_the_pdf_baseline() {
    use crate::execution::ExecutionOwner;
    use crate::Symbology;

    let owner = ExecutionOwner::new(1);
    let mut sources = SourceActors::new();
    sources.attach(owner.frame_client());
    let pixels = [255; 32 * 32];
    let image = MatrixImage { pixels: BarryGray::new(&pixels), width: 32, height: 32, stride: 32 };
    let qr = SymbologySet::EMPTY.with(Symbology::QrCode);
    let maxicode = SymbologySet::EMPTY.with(Symbology::MaxiCode);
    let databar = SymbologySet::EMPTY.with(Symbology::Gs1DataBar);
    let dotcode = SymbologySet::EMPTY.with(Symbology::DotCode);
    let han_xin = SymbologySet::EMPTY.with(Symbology::HanXin);
    for (requested, enabled, opportunities) in [
        (qr.with(Symbology::MaxiCode), [false, true, false, false, true, false, false, false], 2),
        (qr, [false, true, false, false, false, false, false, false], 1),
        (maxicode, [false, false, false, false, true, false, false, false], 1),
        (databar, [false, false, false, false, false, true, false, false], 1),
        (dotcode, [false, false, false, false, false, false, true, false], 1),
        (han_xin, [false, false, false, false, false, false, false, true], 1),
        (SymbologySet::from_bits(0x66e70).unwrap(), [true, true, true, true, true, false, false, false], 4),
        (SymbologySet::from_bits(0x6ee70).unwrap(), [true, true, true, true, true, true, false, false], 5),
        (SymbologySet::ALL, [true; FAMILIES], 7),
        (SymbologySet::EMPTY, [false; FAMILIES], 0),
    ] {
        owner.with_frame(image, f64::INFINITY, requested, FrameMode::Localize, || {
            sources.begin(FrameMode::Localize, requested.into());
            assert_eq!(sources.enabled, enabled);
            assert_eq!(sources.pending_source_opportunities(), opportunities);
            assert_eq!(sources.advance(false, false, None), None);
            for (family, enabled) in enabled.into_iter().enumerate() {
                let state = sources.actors[family].as_ref().unwrap().lock().unwrap();
                assert_eq!(state.work, if enabled { Work::Source } else { Work::Idle });
                if enabled {
                    // PDF is not counted as speculative source competition,
                    // but its own turn receives the same base opportunity.
                    assert_eq!(state.opportunities, opportunities + i64::from(family == PDF));
                }
            }
            sources.retire();
        });
    }
}
