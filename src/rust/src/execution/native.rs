// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Native numerical publication and per-scanner execution ownership.
//! Jobs publish borrowed spans under synchronization and helpers claim disjoint
//! tiles. Completion/drain barriers retire every reader before borrowed storage
//! can leave scope. Fatal worker/unwind failures poison the registration; deadline
//! expiry and cancellation are distinct terminal states, not fatal failures.

//! Synchronous numerical borrows backed by one shared process worker pool.
//! Frame roots and private actors have a separate, longer drain authority.
use super::MatrixImage;
use crate::options::{EanUpcSubtypeSet, ExecutionOptions, ItfOptions, QrSubtypeSet, SymbologySet};
use crate::InitError;
#[path = "native_pool.rs"]
mod pool;
pub(crate) use pool::{FrameClient, LocalizationScope};
#[cfg(test)]
use super::FrameTask;
use super::{FrameTaskHandle, FramePriority};
use crate::algorithm::{self, BarryGray, DecodeEvidencePreparation, DecodeNumericalLane,
    DecodeNumerics, DecodePatternLane, DecodeRunResult, DecodeRunWave,
    MatrixJobResult, MatrixJobWave, QRFrontend, DataMatrixFrontend, CNNRegion, PortableWorkspace, RegionDecoderKernel,
    ItfRejectedSpans, RecordPool, RunInputSlots, FAMILY_ITF};
use crate::clock::perf_counter;
use crate::pipeline::records::QrSourceIdentity;
use std::cell::Cell;
use std::marker::PhantomData;
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::rc::Rc;
use std::sync::{Arc, Condvar, Mutex, MutexGuard};
use std::thread::{self, JoinHandle, ThreadId};

const CAPACITY: usize = 2048;
const QUEUED: u8 = 0;
const RUNNING: u8 = 1;
const COMPLETE: u8 = 2;
const CANCELLED: u8 = 3;
const DEADLINE: u8 = 4;

#[derive(Clone, Copy)]
struct Read<T> { ptr: *const T, len: usize }
#[derive(Clone, Copy)]
struct Write<T> { ptr: *mut T, len: usize }
impl<T> Read<T> {
    /// Construct retained state and initialize its buffers and lifecycle sentinels before recognition.
    fn new(s: &[T]) -> Self { Self { ptr: s.as_ptr(), len: s.len() } }
    /// Form a validated borrowed scratch span for one numerical descriptor.
    unsafe fn slice<'a>(self) -> &'a [T] { std::slice::from_raw_parts(self.ptr, self.len) }
    /// Copy retained matrix input metadata into the lane-local region before frontend execution.
    fn region(self) -> (usize, usize) { region(self.ptr, self.len) }
}
impl<T> Write<T> {
    /// Construct retained state and initialize its buffers and lifecycle sentinels before recognition.
    fn new(s: &mut [T]) -> Self { Self { ptr: s.as_mut_ptr(), len: s.len() } }
    // Only this job's disjoint destination is materialized, never the parent slice.
    /// Execute one numerical tile with its global base and exclusive stop coordinates.
    unsafe fn tile<'a>(self, first: usize, stop: usize) -> &'a mut [T] {
        assert!(first <= stop && stop <= self.len);
        std::slice::from_raw_parts_mut(self.ptr.add(first), stop - first)
    }
    /// Copy retained matrix input metadata into the lane-local region before frontend execution.
    fn region(self) -> (usize, usize) { region(self.ptr, self.len) }
}
/// Copy retained matrix input metadata into the lane-local region before frontend execution.
fn region<T>(ptr: *const T, len: usize) -> (usize, usize) {
    let first = ptr as usize;
    (first, first.checked_add(len.checked_mul(std::mem::size_of::<T>()).expect("span overflow")).expect("span overflow"))
}
/// Check whether the element spans are nonoverlapping before selecting vector loads/stores.
fn disjoint(reads: &[(usize, usize)], writes: &[(usize, usize)]) {
    for (i, &(a, b)) in writes.iter().enumerate() {
        for &(c, d) in reads.iter().chain(writes[..i].iter()) {
            assert!(a == b || c == d || b <= c || d <= a, "overlapping decoding spans");
        }
    }
}
/// Convert a nonnegative extent to target usize; panic instead of wrapping.
fn size(n: i64) -> usize { usize::try_from(n).expect("negative decoding extent") }
/// Compute a checked allocation/span extent; reject negative or overflowing dimensions.
fn product(a: i64, b: i64) -> usize { size(a.checked_mul(b).expect("decoding extent overflow")) }
/// Wrap the fixture bytes with explicit dimensions/stride for frame-borrow tests.
fn image(pixels: BarryGray, width: i64, height: i64, stride: i64) -> Read<u8> {
    assert!(width > 0 && height > 0 && stride >= width, "invalid borrowed grayscale image");
    let data = pixels.as_slice();
    let (ptr, len) = (data.as_ptr(), data.len());
    let needed = (height - 1).checked_mul(stride).and_then(|n| n.checked_add(width)).expect("image extent overflow");
    assert!(len >= size(needed), "short borrowed grayscale image");
    Read { ptr, len }
}

#[derive(Clone, Copy)]
struct RunOutput { threshold: Write<f64>, runs: Write<f64>, reverse: Write<f64>, edges: Write<f64> }
#[derive(Clone, Copy)]
struct PatternInput { runs: Read<f64>, count: i64, first_black: bool }
#[derive(Clone, Copy)]
struct MatrixInput {
    corners:[f64;8], family:i64, matrix_rows:i64, matrix_columns:i64, matrix_size:i64, matrix_origin:i64, matrix_polarity:i64,
    qr_subtypes:QrSubtypeSet,
    matrix_threshold:f64, matrix_contrast:f64, matrix_error:f64,
}
#[derive(Clone, Copy)]
enum Operation {
    Vacant,
    Sample { pixels: Read<u8>, width:i64, height:i64, stride:i64, origins:Read<f64>, deltas:Read<f64>, columns:i64, values:Write<f64>, valid:Write<i64> },
    Moments { pixels:Read<u8>, width:i64, height:i64, stride:i64, quad:Read<f64>, rows:i64, columns:i64, observed_only:bool },
    Guards { profile:Read<f64>, count:i64, kind:i64, positions:Read<f64>, widths:Read<f64>, minimum:f64, maximum:f64, errors:Write<f64>, amplitudes:Write<f64> },
    Observations { profile:Read<f64>, count:i64, envelope:Read<f64>, offset:i64, side:i64, digits:i64, warp:i64, observed:Write<f32>, energies:Write<f32> },
    Correlations { observed:Read<f32>, energies:Read<f32>, observations:i64, digits:i64, side:i64, screen:bool, warp:i64, minimum:f32, maximum:f32, scores:Write<f32> },
    Seeds { pixels:Read<u8>, width:i64, height:i64, stride:i64, forward:bool, first_cell:i64, cols:i64, rows:i64, nx:i64, ny:i64, features:Write<f64>, changes:Write<i64> },
    Flanks { pixels:Read<u8>, width:i64, height:i64, stride:i64, x:f64, y:f64, dx:f64, dy:f64, positions:Read<i64>, values:Write<f64>, valid:Write<i64> },
    Runs { profile:Read<f64>, start:i64, n:i64, black:Read<f64>, white:Read<f64>, prefix:Read<f64>, low:f64, high:f64, window:i64, run_limit:i64, outputs:[RunOutput;5] },
    Patterns { inputs:[PatternInput;50], retail_subtypes:EanUpcSubtypeSet, itf_options:ItfOptions },
    Matrix { pixels:Read<u8>, width:i64, height:i64, stride:i64, inputs:Read<MatrixInput>, admit_until:Read<f64>, known_corners:Read<f64>, known_identities:Read<QrSourceIdentity>, known_warps:Read<f64>, known_count:i64, qr_subtypes:QrSubtypeSet },
}
struct Descriptor { op: Operation, deadline:f64, requested:SymbologySet, first:usize, stop:usize, tile:usize }
// SAFETY: This private slot alone transfers raw borrowed spans. No generated
// object/Rc/BarryGray is transferred. A claim increments running under the same
// mutex that guards publication/removal. The descriptor and all buffers remain
// alive until running==0 and queued work is cancelled. Outputs are validated
// nonaliasing before publication; each job constructs only its exclusive tile.
#[derive(Clone, Copy)]
struct BorrowedSlot(*const Descriptor);
unsafe impl Send for BorrowedSlot {}
unsafe impl Sync for BorrowedSlot {}

#[derive(Clone, Copy)]
struct OwnedResult {
    complete:bool, accepted:bool, inverted:bool, bytes:[u8;256], len:usize, symbology:u8,
    start:i64, end:i64, error:f64, modules:i64,
}
impl OwnedResult {
    const EMPTY:Self = Self { complete:false, accepted:false, inverted:false, bytes:[0;256], len:0, symbology:0, start:-1, end:-1, error:1e30, modules:0 };
    /// Copy completed QR frontend fields into separate reusable result storage, preserving acceptance separately.
    fn capture(r:&DecodeRunResult) -> Self {
        assert!(r.text.len() <= 256, "pattern UTF8 result exceeds bounded slot");
        let mut out = Self::EMPTY;
        out.complete=r.complete; out.accepted=r.accepted; out.inverted=r.inverted; out.len=r.text.len();
        out.bytes[..out.len].copy_from_slice(r.text.as_bytes());
        out.symbology = match r.symbology.as_str() { ""=>0, "EAN_13"=>1, "EAN_8"=>2, "UPC_A"=>3, "UPC_E"=>4, "CODE_128"=>5, "CODE_39"=>6, "CODE_93"=>7, "ITF"=>8, "ITF_14"=>9, "IATA_2_OF_5"=>10, _=>panic!("unknown pattern symbology") };
        if out.accepted {
            assert!(out.symbology>0, "accepted pattern has no symbology");
            assert!(valid_linear_text(&r.text,out.symbology), "invalid linear pattern text");
        }
        out.start=r.start_run; out.end=r.end_run; out.error=r.error; out.modules=r.module_count;
        out
    }
    /// Copy a completed packed pattern into its retained result slot.
    fn publish(&self, r:&mut DecodeRunResult) {
        r.complete=self.complete; r.accepted=self.accepted; r.inverted=self.inverted;
        r.text.clear(); r.text.push_str(std::str::from_utf8(&self.bytes[..self.len]).expect("invalid pattern UTF8"));
        r.symbology.clear(); r.symbology.push_str(match self.symbology { 0=>"",1=>"EAN_13",2=>"EAN_8",3=>"UPC_A",4=>"UPC_E",5=>"CODE_128",6=>"CODE_39",7=>"CODE_93",8=>"ITF",9=>"ITF_14",10=>"IATA_2_OF_5",_=>unreachable!() });
        r.start_run=self.start; r.end_run=self.end; r.error=self.error; r.module_count=self.modules;
    }
}
/// Check canonical linear payload shape for the decoded symbology before publication.
fn valid_linear_text(text:&str,symbology:u8)->bool {
    let bytes=text.as_bytes();
    match symbology {
        6 => (1..=64).contains(&bytes.len()) && bytes.iter().all(|&c|b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-. $/+%".contains(&c)),
        7 => (1..=120).contains(&bytes.len()) && bytes.is_ascii(),
        8|9 => {
            if !(2..=128).contains(&bytes.len()) || bytes.len()%2!=0 || !bytes.iter().all(u8::is_ascii_digit) {return false;}
            if symbology==8 {return true;}
            if bytes.len()!=14 {return false;}
            let mut sum=0usize;
            for (i,&digit) in bytes.iter().enumerate() {sum+=(digit-b'0') as usize*if i%2==0 {3}else{1};}
            sum%10==0
        },
        10 => (1..=81).contains(&bytes.len()) && bytes.iter().all(u8::is_ascii_digit),
        _ => true,
    }
}
struct OwnedMatrixResult {
    complete:bool, stop_code:i64, accepted:bool, published:bool, text:String,
    corners:[f64;8], qr_warp:[f64;98], fit:f64, qr_identity:QrSourceIdentity, metadata:[i64;8],
    family:i64, dm_length:i64, dm_metadata:[i64;13],
}
impl OwnedMatrixResult {
    /// Construct retained state and initialize its buffers and lifecycle sentinels before recognition.
    fn new() -> Self {Self {complete:false,stop_code:0,accepted:false,published:false,text:String::new(),corners:[0.;8],qr_warp:[0.;98],fit:1e30,qr_identity:QrSourceIdentity::EMPTY,metadata:[-1,-1,0,0,-1,-1,0,-1],family:0,dm_length:0,dm_metadata:[0,0,0,-1,0,0,0,-1,0,-1,0,0,-1]}}
    /// Copy completed QR frontend fields into separate reusable result storage, preserving acceptance separately.
    fn capture(&mut self, result:&mut MatrixJobResult, payload:&mut [i64]) -> bool {
        self.complete=result.complete;self.stop_code=result.stop_code;
        self.accepted=result.accepted;self.published=false;self.family=result.family;
        if !self.accepted {return self.complete;}
        assert!(result.text.len()<=8192 && result.fit_error.is_finite() && result.fit_error>=0., "invalid matrix result");
        self.text=std::mem::take(&mut result.text);self.fit=result.fit_error;
        self.corners.copy_from_slice(&result.corners[..8]);
        assert!(self.corners.iter().all(|x|x.is_finite()), "nonfinite matrix result corners");
        if self.family==0 {
            self.qr_warp.copy_from_slice(&result.qr_warp[..98]);
            assert!(self.qr_warp.iter().all(|x|x.is_finite()), "nonfinite matrix result warp");
            self.qr_identity=result.qr_identity();
            self.metadata=[result.qr_level,result.qr_mask,result.qr_corrected_codewords,result.qr_fnc1,result.qr_application_indicator,result.qr_sequence_index,result.qr_sequence_count,result.qr_sequence_parity];
        } else {
            assert!(self.family==1 && (0..=4096).contains(&result.dm_payload_length), "invalid DM matrix result");
            self.dm_length=result.dm_payload_length;
            payload[..self.dm_length as usize].copy_from_slice(&result.dm_payload[..self.dm_length as usize]);
            self.dm_metadata=[i64::from(result.dm_has_text),result.dm_rows,result.dm_columns,result.dm_eci,i64::from(result.dm_gs1),result.dm_corrected_codewords,result.dm_macro,result.dm_sequence_index,result.dm_sequence_count,result.dm_sequence_file_id,i64::from(result.dm_reader_programming),result.dm_fnc1_position,result.dm_application_indicator];
        }
        self.complete
    }
    /// Install a numerical descriptor and its bounded work range under publication synchronization.
    fn publish(&mut self, output:&mut MatrixJobResult, payload:&[i64]) {
        if self.published {return;}
        output.reset(); output.complete=self.complete; output.stop_code=self.stop_code; output.accepted=self.accepted;
        if self.accepted {
            output.text=std::mem::take(&mut self.text);output.fit_error=self.fit;output.family=self.family;
            output.corners[..8].copy_from_slice(&self.corners);
            if self.family==0 {
                output.qr_warp[..98].copy_from_slice(&self.qr_warp);
                let m=self.metadata;
                output.qr_version=self.qr_identity.version;output.qr_size=self.qr_identity.size;output.qr_subtype=self.qr_identity.subtype;
                output.qr_level=m[0];output.qr_mask=m[1];
                output.qr_corrected_codewords=m[2];output.qr_fnc1=m[3];output.qr_application_indicator=m[4];
                output.qr_sequence_index=m[5];output.qr_sequence_count=m[6];output.qr_sequence_parity=m[7];
            } else {
                output.dm_payload_length=self.dm_length;
                output.dm_payload[..self.dm_length as usize].copy_from_slice(&payload[..self.dm_length as usize]);
                let m=self.dm_metadata;
                output.dm_has_text=m[0]!=0;output.dm_rows=m[1];output.dm_columns=m[2];output.dm_eci=m[3];output.dm_gs1=m[4]!=0;
                output.dm_corrected_codewords=m[5];output.dm_macro=m[6];output.dm_sequence_index=m[7];output.dm_sequence_count=m[8];
                output.dm_sequence_file_id=m[9];output.dm_reader_programming=m[10]!=0;output.dm_fnc1_position=m[11];output.dm_application_indicator=m[12];
            }
        }
        self.published=true;
    }
}
struct Publication {
    slot:Option<BorrowedSlot>, jobs:usize, next:usize, running:usize,
    states:Box<[u8]>, partials:Box<[[f64;3]]>, counts:[i64;5], blacks:[bool;5], results:[OwnedResult;50],
    // Only the ten ITF pattern leaves can publish rejected run spans.
    itf_rejected:[ItfRejectedSpans;10],
    pattern:bool, numerical_localization:bool, shutdown:bool, fatal:Option<String>, bound:bool,
    metrics:pool::Metrics, frame:pool::FrameState,
    matrix_results:Vec<OwnedMatrixResult>,
    // One heap-direct payload bank; metadata records contain no 32-KiB arrays.
    matrix_payload:Box<[i64]>,
}
// Jobs never create more jobs. Only publication/shutdown wakes idle lanes;
// completion wakes the single owner enforced by require_owner().
struct ExecutionState {
    publication:Mutex<Publication>,
    completed:Condvar, owner:ThreadId, participants:usize, pool:Arc<pool::Pool>,
}
impl ExecutionState {
    /// Construct retained state and initialize its buffers and lifecycle sentinels before recognition.
    fn new(participants:usize,pool:Arc<pool::Pool>)->Arc<Self> {
        Arc::new(Self {publication:Mutex::new(Publication {slot:None,jobs:0,next:0,running:0,states:vec![CANCELLED;CAPACITY].into_boxed_slice(),partials:vec![[0.;3];CAPACITY].into_boxed_slice(),counts:[0;5],blacks:[false;5],results:[OwnedResult::EMPTY;50],itf_rejected:[ItfRejectedSpans::EMPTY;10],matrix_results:std::iter::repeat_with(OwnedMatrixResult::new).take(128).collect(),matrix_payload:vec![0;128*4096].into_boxed_slice(),pattern:false,numerical_localization:false,shutdown:false,fatal:None,bound:false,metrics:pool::Metrics::new(pool.cpus),frame:pool::FrameState::new()}),completed:Condvar::new(),owner:thread::current().id(),participants,pool})
    }
    /// Acquire scheduler/publication state, retaining access for cleanup after mutex poisoning.
    fn lock(&self) -> MutexGuard<'_,Publication> { self.publication.lock().unwrap_or_else(|e| e.into_inner()) }
    /// Wait for terminal publication while preserving the drain barrier for borrowed spans.
    fn wait<'a>(&'a self, p:MutexGuard<'a,Publication>) -> MutexGuard<'a,Publication> { self.wait_allocated(p) }
    /// Reject publication without the owning call's execution authority.
    fn require_owner(&self) { assert_eq!(thread::current().id(),self.owner,"decoding execution used off owner thread"); }
    /// Panic after close (and, for execution state, after a fatal failure).
    fn require_open(&self) {
        self.require_owner(); let p=self.lock();
        assert!(!p.shutdown,"decoding execution is closed");
        if let Some(e)=&p.fatal { panic!("fatal decoding worker error: {e}"); }
    }
    /// Cancel unclaimed work without treating ordinary cancellation as a fatal recognition error.
    fn cancel(p:&mut Publication) { for s in &mut p.states[..p.jobs] { if *s==QUEUED { *s=CANCELLED; } } }
    /// Install a numerical descriptor and its bounded work range under publication synchronization.
    fn publish(p:&mut Publication,slot:BorrowedSlot) {
        // This attribution belongs to the immutable publication, not to the
        // owner's later scope/parking state. Every claimed helper closes its
        // own interval before drain can retire this publication.
        assert!(p.slot.is_none());
        assert!(p.metrics.call_active, "numerical publication outside execution call");
        p.numerical_localization=p.metrics.owner_depth>0;
        p.slot=Some(slot);
    }
    /// Retire outstanding claims before any borrowed input or output can be released.
    fn drain(&self, cancel:bool) {
        let mut p=self.lock();
        if cancel { Self::cancel(&mut p); }
        while p.running != 0 { p=self.wait(p); }
        p.slot=None; p.jobs=0; p.pattern=false;p.numerical_localization=false;
    }
    /// Raise the retained fatal execution error after synchronized work has been retired.
    fn fatal(&self) {
        let p=self.lock(); if let Some(e)=&p.fatal { panic!("fatal decoding worker error: {e}"); }
    }
    /// Claim queued work under synchronized reader/phase accounting.
    fn claim(&self, lane_id:usize, family:Option<usize>) -> Option<(BorrowedSlot,usize)> {
        // Caller claims require a live CPU permit; expiry still marks queued
        // work below so a permit-free owner can drain and publish finished rows.
        let mut p=self.lock();
        if p.shutdown || p.fatal.is_some() { return None; }
        if lane_id!=0 && p.metrics.active>=self.participants {return None;}
        let slot=p.slot?;
        let deadline=unsafe { (*slot.0).deadline };
        if perf_counter() >= deadline {
            let jobs=p.jobs;
            for s in &mut p.states[..jobs] { if *s==QUEUED { *s=DEADLINE; } }
            self.completed.notify_one(); return None;
        }
        if lane_id==0 && !p.metrics.owner_active {return None;}
        let candidate = if p.pattern {
            // Each lane starts useful work in its own family, then scans all
            // families. The caller's explicit barrier retains its logical prefix.
            let preferred=family.unwrap_or(lane_id%5);
            (0..10).map(|n| preferred*10+n).find(|&id|p.states[id]==QUEUED)
                .or_else(|| if family.is_none() { (0..50).map(|n|(preferred*10+n)%50).find(|&id|p.states[id]==QUEUED) } else {None})
        } else {
            while p.next<p.jobs && p.states[p.next]!=QUEUED {p.next+=1;}
            if p.next<p.jobs {let id=p.next;p.next+=1;Some(id)} else {None}
        };
        if let Some(id)=candidate {
            p.states[id]=RUNNING;p.running+=1;
            if lane_id!=0 {p.metrics.enter(lane_id);if p.numerical_localization {p.metrics.localization(1);}}
            Some((slot,id))
        } else {None}
    }
    /// Retire the frame root, optionally cancelling unclaimed actors, after all readers drain.
    fn finish(&self, id:usize, lane_id:usize, outcome:Result<JobResult,Box<dyn std::any::Any+Send>>) {
        let mut p=self.lock();
        match outcome {
            Ok(r)=> { p.states[id]=if r.complete {COMPLETE} else {DEADLINE}; p.partials[id]=r.moments;
                if id<5 {p.counts[id]=r.count; p.blacks[id]=r.black;}
                if p.pattern {p.results[id]=r.pattern;} },
            Err(payload)=> { p.states[id]=CANCELLED;
                let message=if let Some(s)=payload.downcast_ref::<&str>() {(*s).to_owned()} else if let Some(s)=payload.downcast_ref::<String>() {s.clone()} else {"worker panic".to_owned()};
                if p.fatal.is_none() {p.fatal=Some(message);} Self::cancel(&mut p); },
        }
        p.running-=1;
        if lane_id!=0 {if p.numerical_localization {p.metrics.localization(-1);}p.metrics.leave();}
        self.completed.notify_all();
    }
}
struct JobResult { complete:bool, moments:[f64;3], count:i64, black:bool, pattern:OwnedResult }
impl JobResult {
    /// Completed empty publication with zero moments/count and no pattern evidence.
    fn new() -> Self {Self {complete:true,moments:[0.;3],count:0,black:false,pattern:OwnedResult::EMPTY}}
}

struct MatrixScratch {
    region: CNNRegion,
    result: MatrixJobResult,
}
impl MatrixScratch {
    /// Construct retained state and initialize its buffers and lifecycle sentinels before recognition.
    fn new() -> Self {
        Self { region: CNNRegion::new(), result: MatrixJobResult::new() }
    }
}

// The caller's lane cannot retain wave geometry, even if execution unwinds.
struct KnownSources<'a>(&'a mut QRFrontend);
impl Drop for KnownSources<'_> {
    /// Retire the scope/resource on every exit, including unwind, before borrowed state can escape.
    fn drop(&mut self) { self.0.clear_known_sources(); }
}
/// Run one admitted matrix-family frontend with known-source cleanup on every exit.
unsafe fn execute_matrix(records:&RecordPool, d:&Descriptor, id:usize, qr:&mut QRFrontend, dm:&mut DataMatrixFrontend, scratch:&mut MatrixScratch, state:&ExecutionState) -> JobResult {
    let (pixels,width,height,stride,inputs,admit_until,known_corners,known_identities,known_warps,known_count,qr_subtypes)=match d.op {
        Operation::Matrix{pixels,width,height,stride,inputs,admit_until,known_corners,known_identities,known_warps,known_count,qr_subtypes}=>
            (pixels,width,height,stride,inputs,admit_until,known_corners,known_identities,known_warps,known_count,qr_subtypes),
        _=>panic!("not a matrix wave"),
    };
    let scope = KnownSources(qr);
    scope.0.set_subtypes(qr_subtypes);
    scope.0.prepare_known_sources(records,known_corners.slice(),known_identities.slice(),known_warps.slice(),known_count);
    let input=&inputs.slice()[id];
    let region=&mut scratch.region;
    region.corners[..8].copy_from_slice(&input.corners);
    region.matrix_family=input.family;region.matrix_size=input.matrix_size;region.matrix_origin=input.matrix_origin;
    region.qr_subtypes=input.qr_subtypes;
    region.matrix_rows=input.matrix_rows;region.matrix_columns=input.matrix_columns;
    region.matrix_polarity=input.matrix_polarity;region.matrix_threshold=input.matrix_threshold;
    region.matrix_contrast=input.matrix_contrast;region.matrix_error=input.matrix_error;
    // All decoder state stays thread-local; only copied primitive results cross.
    scratch.result.execute(records,&mut *scope.0,dm,&scratch.region,BarryGray::new(pixels.slice()),width,height,stride,input.family,d.deadline,admit_until.slice()[id],d.requested);
    let complete = {
        let mut publication = state.lock();
        let Publication { matrix_results, matrix_payload, .. } = &mut *publication;
        matrix_results[id].capture(&mut scratch.result, &mut matrix_payload[id * 4096..(id + 1) * 4096])
    };
    let mut result=JobResult::new();result.complete=complete;result
}

/// Execute one pattern leaf on either lane, retaining rejected spans only for ITF.
unsafe fn execute_pattern(state:&ExecutionState, d:&Descriptor, id:usize, lane:&mut DecodePatternLane,
    scratch:&mut DecodeRunResult) -> JobResult {
    let Operation::Patterns{inputs,retail_subtypes,itf_options}=&d.op else {panic!("not a pattern wave");};
    let input=inputs[id];
    let family=(id/10) as i64;
    lane.execute(input.runs.slice(),input.count,input.first_black,family,
        d.requested,*retail_subtypes,*itf_options,d.deadline,scratch);
    let mut result=JobResult::new();
    result.complete=scratch.complete;
    if result.complete {
        result.pattern=OwnedResult::capture(scratch);
        if family == FAMILY_ITF && super::has_itf_evidence(&scratch.rejected) {
            // This claim remains running until finish marks its result readable.
            state.lock().itf_rejected[id%10]=scratch.rejected;
        }
    }
    result
}

// This is the sole general leaf invocation switch. It contains no recognition policy.
unsafe fn execute(d:&Descriptor, id:usize, lane:&mut DecodeNumericalLane, pattern:Option<(&mut DecodePatternLane,&mut DecodeRunResult)>, matrix_and_state:Option<(&RecordPool,&mut QRFrontend,&mut DataMatrixFrontend,&mut MatrixScratch,&ExecutionState)>, moments:&mut [f64;3]) -> JobResult {
    let first=d.first+id*d.tile; let stop=(first+d.tile).min(d.stop);
    let a=first as i64; let b=stop as i64; let mut result=JobResult::new();
    macro_rules! gray { ($p:expr) => { BarryGray::new($p.slice()) }; }
    match d.op {
        Operation::Vacant => panic!("unpublished decoding descriptor"),
        Operation::Sample{pixels,width,height,stride,origins,deltas,columns,values,valid} => lane.sample_span(gray!(pixels),width,height,stride,origins.slice(),deltas.slice(),columns,a,b,a,values.tile(first,stop),valid.tile(first,stop)),
        Operation::Moments{pixels,width,height,stride,quad,rows,columns,observed_only} => {
            result.complete=lane.moment_span(gray!(pixels),width,height,stride,quad.slice(),rows,columns,observed_only,a,b,moments,d.deadline); result.moments=*moments;
        },
        Operation::Guards{profile,count,kind,positions,widths,minimum,maximum,errors,amplitudes} => lane.guard_span(profile.slice(),count,kind,positions.slice(),widths.slice(),a,b,a,minimum,maximum,errors.tile(first,stop),amplitudes.tile(first,stop)),
        Operation::Observations{profile,count,envelope,offset,side,digits,warp,observed,energies} => lane.observation_span(profile.slice(),count,envelope.slice(),offset,side,digits,warp,a,b,a,observed.tile(first*28,stop*28),energies.tile(first,stop)),
        Operation::Correlations{observed,energies,observations,digits,side,screen,warp,minimum,maximum,scores} => {
            let base=if screen {0} else {size(side)*18720};
            lane.correlation_span(observed.slice(),energies.slice(),digits,side,screen,warp,observations,a,b,(base+first) as i64,minimum,maximum,scores.tile(base+first,base+stop));
        },
        Operation::Seeds{pixels,width,height,stride,forward,first_cell,cols,rows,nx,ny,features,changes} => lane.seed_span(gray!(pixels),width,height,stride,forward,first_cell,cols,rows,nx,ny,a,b,a,features.tile(first*3,stop*3),changes.tile(first*2,stop*2)),
        Operation::Flanks{pixels,width,height,stride,x,y,dx,dy,positions,values,valid} => lane.flank_span(gray!(pixels),width,height,stride,x,y,dx,dy,positions.slice(),a,b,a,values.tile(first*10,stop*10),valid.tile(first*10,stop*10)),
        Operation::Runs{profile,start,n,black,white,prefix,low,high,window,run_limit,outputs} => {
            let out=outputs[first];
            result.complete=lane.run_mode_span(profile.slice(),start,n,a,black.slice(),white.slice(),prefix.slice(),low,high,window,out.threshold.tile(0,out.threshold.len),out.runs.tile(0,out.runs.len),out.reverse.tile(0,out.reverse.len),out.edges.tile(0,out.edges.len),run_limit,d.deadline);
            result.count=lane.encoded_count; result.black=lane.encoded_first_black;
        },
        Operation::Patterns{..} => {
            let (lane,scratch)=pattern.expect("missing pattern lane");
            // The helper's publication state travels with its matrix resources.
            let state=matrix_and_state.expect("missing helper publication state").4;
            result=execute_pattern(state,d,id,lane,scratch);
        },
        Operation::Matrix{..} => {
            let (records,qr,dm,scratch,state)=matrix_and_state.expect("missing matrix lane");
            result=execute_matrix(records,d,id,qr,dm,scratch,state);
        },
    }
    result
}

/// Scanner-scoped execution registration; callers must retire it before helper-pool shutdown.
pub struct ExecutionOwner {
    state:Arc<ExecutionState>, registered:bool, in_call:Cell<bool>, local:PhantomData<Rc<()>>,
}
impl ExecutionOwner {
    /// Reserve CPU participation and bind one owner to a healthy generation.
    pub(crate) fn try_new(options: ExecutionOptions) -> Result<Self, InitError> {
        let state = pool::register(options)?;
        Ok(Self {state,registered:true,in_call:Cell::new(false),local:PhantomData})
    }
    /// Construct with an explicit caller-inclusive participant count in kernel tests.
    #[cfg(test)]
    pub fn new(participants:usize) -> Self {
        assert_ne!(participants, 0);
        Self::try_new(ExecutionOptions { max_participants: participants }).unwrap()
    }
    /// Attach frame sources and the workspace decoder to this owner; binding is exclusive.
    pub fn bind_workspace(&self, workspace:&mut PortableWorkspace) { workspace.attach_sources(self.frame_client());self.bind_decoder(&mut workspace.decoder); }
    /// Bind the decoder numerical backend to this owner, preserving its requested format set.
    pub fn bind_decoder(&self, decoder:&mut RegionDecoderKernel) { self.bind_numerics(&mut decoder.numerics); }
    /// Bind one unbound numerical backend; repeated binding or a closed owner panics.
    pub fn bind_numerics(&self, numerics:&mut DecodeNumerics) {
        self.state.require_open(); assert!(numerics.__barry_execution.is_none(),"numerics already execution-bound");
        // Construct caller result state before committing the binding.
        let client=ExecutionClient {state:Arc::clone(&self.state),requested:numerics.requested,pattern:Box::new(Descriptor {op:Operation::Vacant,deadline:f64::INFINITY,requested:numerics.requested,first:0,stop:0,tile:1}),matrix_inputs:vec![MatrixInput {corners:[0.;8],family:0,matrix_rows:0,matrix_columns:0,matrix_size:0,matrix_origin:0,qr_subtypes:QrSubtypeSet::EMPTY,matrix_polarity:0,matrix_threshold:127.5,matrix_contrast:255.,matrix_error:0.};128].into_boxed_slice(),matrix_scratch:MatrixScratch::new(),active:false,matrix_active:false,result:DecodeRunResult::new(),moments:[0.;3],closed:false,local:PhantomData};
        {let mut p=self.state.lock(); assert!(!p.bound,"executor already bound"); p.bound=true;}
        numerics.__barry_execution=Some(client);
    }
    /// Enter one nonreentrant recognition call and retire its work on every exit.
    /// An unwind drains borrowed jobs and permanently poisons the owner; ordinary
    /// deadline expiry is not poisoning.
    pub fn with_call<T>(&self, body:impl FnOnce()->T) -> T {
        self.state.require_open(); assert!(!self.in_call.replace(true),"reentrant decoding call");
        let numerical_only=self.state.lock().frame.root.is_none();
        if numerical_only {self.reset_call_metrics();}
        self.state.enter_owner();self.state.lock().metrics.call_active=true;
        struct Scope<'a>(&'a ExecutionOwner);
        impl Drop for Scope<'_> {fn drop(&mut self) {
            self.0.state.drain(true);self.0.state.frame_drain(true);
            {let mut p=self.0.state.lock();self.0.state.leave_owner(&mut p);p.metrics.call_active=false;}
            self.0.in_call.set(false);
            if thread::panicking() {let mut p=self.0.state.lock(); if p.fatal.is_none() {p.fatal=Some("owner decoding call unwound".into());}}
        }}
        let scope=Scope(self); let result=body(); drop(scope); self.state.fatal(); result
    }
    /// Retire pending execution and mark this object closed; subsequent recognition is invalid.
    /// Retained outputs are separate from borrowed input lifetimes.
    pub fn close(&mut self) {
        self.state.require_owner();if !self.registered {return;}
        {let mut p=self.state.lock(); p.shutdown=true; ExecutionState::cancel(&mut p);}
        self.state.frame_drain(true);self.state.drain(true);
        pool::unregister(&self.state);self.registered=false;
    }
}
impl Drop for ExecutionOwner {fn drop(&mut self) {self.close();}}

/// Exclusive bound numerical client with retained job metadata and helper lanes.
pub struct ExecutionClient {
    state:Arc<ExecutionState>, pattern:Box<Descriptor>, active:bool, result:DecodeRunResult,
    matrix_active:bool,
    matrix_inputs:Box<[MatrixInput]>,
    matrix_scratch:MatrixScratch,
    requested:SymbologySet, moments:[f64;3], closed:bool, local:PhantomData<Rc<()>>,
}
impl std::fmt::Debug for ExecutionClient {fn fmt(&self,f:&mut std::fmt::Formatter<'_>)->std::fmt::Result {f.debug_struct("ExecutionClient").field("closed",&self.closed).finish()}}
impl ExecutionClient {
    /// Replace admission formats while numerical mutation is allowed, before a wave begins.
    pub(crate) fn set_symbologies(&mut self,requested:SymbologySet) {self.numeric();self.requested=requested;}
    /// Create a guard that drains and poisons execution if a borrowed decoding scope unwinds.
    pub(crate) fn unwind_scope(&self) -> PatternUnwind { PatternUnwind(Arc::clone(&self.state)) }
    /// Retire outstanding work and poison the owner after a matrix borrow-scope failure.
    pub(crate) fn abort_matrix(&mut self) {
        self.state.drain(true);self.pattern.op=Operation::Vacant;
        let mut p=self.state.lock();
        if p.fatal.is_none() {p.fatal=Some("owner decoding borrow scope unwound".into());}
    }
    /// Report whether a fatal execution error has been recorded, not ordinary expiry.
    pub(crate) fn matrix_failed(&self) -> bool { self.state.lock().fatal.is_some() }
    /// Panic after close (and, for execution state, after a fatal failure).
    fn require_open(&self) {assert!(!self.closed,"decoding execution client is closed"); self.state.require_open();}
    /// Require an idle/open execution phase before direct numerical mutation.
    fn numeric(&self) {self.require_open(); assert!(!self.active && !self.matrix_active,"numerical mutation during decoding wave"); assert!(self.state.lock().slot.is_none(),"overlapping decoding dispatch");}
    /// Require idle, open execution before directly mutating caller-provided numerical scratch.
    pub(crate) fn require_local_numerics(&self) { self.numeric(); }
    /// Execute a bounded numerical wave and drain every claimed tile before returning.
    /// The original deadline limits new claims; completed tiles are not recomputed on expiry.
    fn dispatch(&mut self, lane:&mut DecodeNumericalLane, op:Operation, total:usize, tile:usize, deadline:f64) -> bool {
        self.numeric(); assert!(tile>0);
        let mut base=0;
        while base<total {
            if perf_counter()>=deadline {return false;}
            let stop=total.min(base.saturating_add(CAPACITY*tile));
            let descriptor=Descriptor {op,deadline,requested:self.requested,first:base,stop,tile};
            let jobs=(stop-base+tile-1)/tile;
            {let mut p=self.state.lock();p.jobs=jobs;p.next=0;p.pattern=false;p.states[..jobs].fill(QUEUED);ExecutionState::publish(&mut p,BorrowedSlot(&descriptor));}self.state.pool.wake_for(self.state.participants);
            // Guard is installed before a caller leaf can unwind. A worker panic
            // also acknowledges first, cancels the queue, and is rethrown below.
            struct Drain<'a>(&'a ExecutionState);
            impl Drop for Drain<'_> {fn drop(&mut self){self.0.drain(true);}}
            let guard=Drain(&self.state);
            loop {
                if let Some((slot,id))=self.state.claim(0,None) {
                    let outcome=catch_unwind(AssertUnwindSafe(||unsafe {execute(&*slot.0,id,lane,None,None,&mut self.moments)}));
                    self.state.finish(id,0,outcome);
                } else {
                    let mut p=self.state.lock();
                    if !p.states[..jobs].iter().any(|&s|s==QUEUED || s==RUNNING) {break;}
                    p=self.state.wait(p); drop(p);
                }
            }
            let complete={let p=self.state.lock();p.states[..jobs].iter().all(|&s|s==COMPLETE)};
            drop(guard); self.state.fatal();
            if !complete {return false;}
            base=stop;
        }
        perf_counter()<deadline
    }
    /// Sample pixel-space row origins/deltas into values and validity flags.
    /// Widths/heights are pixels and stride is bytes; outputs are row-major.
    /// Validated buffers must remain borrowed until dispatch drains.
    pub(crate) fn sample_rows(&mut self, lane:&mut DecodeNumericalLane, pixels:BarryGray, width:i64, height:i64, stride:i64, origins:&[f64], deltas:&[f64], rows:i64, columns:i64, values:&mut [f64], valid:&mut [i64], deadline:f64) -> bool {
        self.numeric(); let pixels=image(pixels,width,height,stride);
        assert!(rows>=0 && (1..=2048).contains(&columns));
        let total=product(rows,columns);
        assert!(origins.len()>=product(rows,2) && deltas.len()>=product(rows,2) && values.len()>=total && valid.len()>=total);
        let origins=Read::new(origins); let deltas=Read::new(deltas); let values=Write::new(values); let valid=Write::new(valid);
        disjoint(&[pixels.region(),origins.region(),deltas.region()],&[values.region(),valid.region()]);
        // A tile touches at most two rows (and hence never exceeds the
        // maintained four-row batch bound), even for single-column grids.
        self.dispatch(lane,Operation::Sample{pixels,width,height,stride,origins,deltas,columns,values,valid},total,size(columns).min(256),deadline)
    }
    /// Compute source sample moments in fixed tiles, then fold partials in order.
    /// Only completed dispatch publishes the final three moments; expiry is reported false.
    pub(crate) fn source_moments(&mut self, lane:&mut DecodeNumericalLane, pixels:BarryGray, width:i64, height:i64, stride:i64, quad:&[f64], rows:i64, columns:i64, observed_only:bool, moments:&mut [f64], deadline:f64) -> bool {
        self.numeric(); let pixels=image(pixels,width,height,stride);
        assert!((2..=128).contains(&rows) && (2..=256).contains(&columns) && quad.len()>=8 && moments.len()>=3);
        let quad=Read::new(quad);
        disjoint(&[pixels.region(),quad.region()],&[region(moments.as_ptr(),moments.len())]);
        if !self.dispatch(lane,Operation::Moments{pixels,width,height,stride,quad,rows,columns,observed_only},product(rows,columns),256,deadline) {return false;}
        // Exact integer gradient products; logical tile order is retained.
        let p=self.state.lock(); self.moments.fill(0.);
        for partial in &p.partials[..(product(rows,columns)+255)/256] {
            for component in 0..3 {self.moments[component]+=partial[component];}
        }
        moments[..3].copy_from_slice(&self.moments); true
    }
    /// Evaluate guard positions/widths against the supplied profile into errors and amplitudes.
    /// Profile coordinates are sample units; output spans belong to the caller until dispatch returns.
    pub fn guard_scores(&mut self, lane:&mut DecodeNumericalLane, profile:&[f64], count:i64, kind:i64, positions:&[f64], widths:&[f64], candidates:i64, minimum_amplitude:f64, maximum_amplitude:f64, errors:&mut [f64], amplitudes:&mut [f64], deadline:f64) -> bool {
        self.numeric(); assert!((1..=2048).contains(&count) && (0..=2).contains(&kind) && profile.len()>=size(count));
        let total=size(candidates);
        assert!(positions.len()>=total && widths.len()>=total && errors.len()>=total && amplitudes.len()>=total);
        let profile=Read::new(profile); let positions=Read::new(positions); let widths=Read::new(widths); let errors=Write::new(errors); let amplitudes=Write::new(amplitudes);
        disjoint(&[profile.region(),positions.region(),widths.region()],&[errors.region(),amplitudes.region()]);
        self.dispatch(lane,Operation::Guards{profile,count,kind,positions,widths,minimum:minimum_amplitude,maximum:maximum_amplitude,errors,amplitudes},total,16,deadline)
    }
    /// Produce 28-sample binary32 digit observations and energies for selected warps.
    /// Digits are four or six per side; warp hypotheses occupy the fixed 13-warp layout.
    pub fn digit_observations(&mut self, lane:&mut DecodeNumericalLane, profile:&[f64], count:i64, envelope:&[f64], envelope_offset:i64, side:i64, digits:i64, first_warp:i64, warp_count:i64, observed:&mut [f32], energies:&mut [f32], deadline:f64) -> bool {
        self.numeric();
        assert!((digits==4 || digits==6) && (0..=1).contains(&side) && first_warp>=0 && warp_count>=0 && first_warp<=13 && warp_count<=13-first_warp && (1..=2048).contains(&count) && profile.len()>=size(count));
        let total=product(warp_count,digits);
        assert!(envelope_offset>=0 && size(envelope_offset).checked_add(8).is_some_and(|n|envelope.len()>=n) && observed.len()>=total*28 && energies.len()>=total);
        let profile=Read::new(profile); let envelope=Read::new(envelope); let observed=Write::new(observed); let energies=Write::new(energies);
        disjoint(&[profile.region(),envelope.region()],&[observed.region(),energies.region()]);
        self.dispatch(lane,Operation::Observations{profile,count,envelope,offset:envelope_offset,side,digits,warp:first_warp,observed,energies},total,1,deadline)
    }
    /// Correlate observations against retained digit models, preserving per-model reduction order.
    /// Screen mode emits observation scores; full mode writes the fixed model-cost layout.
    pub fn digit_correlations(&mut self, lane:&mut DecodeNumericalLane, observed:&[f32], energies:&[f32], observations:i64, digits:i64, side:i64, screen:bool, first_warp:i64, minimum_amplitude:f64, maximum_amplitude:f64, scores:&mut [f32], deadline:f64) -> bool {
        self.numeric();
        assert!((digits==4 || digits==6) && (0..=1).contains(&side) && (0..=78).contains(&observations) && (0..=13).contains(&first_warp) && (observations==0 || first_warp+(observations-1)/digits<13));
        let n=size(observations); assert!(observed.len()>=n*28 && energies.len()>=n && scores.len()>=if screen {n} else {37440});
        let observed=Read::new(observed); let energies=Read::new(energies); let scores=Write::new(scores);
        disjoint(&[observed.region(),energies.region()],&[scores.region()]);
        self.dispatch(lane,Operation::Correlations{observed,energies,observations,digits,side,screen,warp:first_warp,minimum:minimum_amplitude as f32,maximum:maximum_amplitude as f32,scores},if screen {n} else if n>0 {18720} else {0},if screen {1} else {128},deadline)
    }
    /// Sample directional seed-cell features and intensity changes into caller-provided outputs.
    pub(crate) fn seed_features(&mut self, lane:&mut DecodeNumericalLane, pixels:BarryGray, width:i64, height:i64, stride:i64, forward:bool, first_cell:i64, cell_count:i64, cols:i64, rows:i64, nx:i64, ny:i64, features:&mut [f64], changes:&mut [i64], deadline:f64) -> bool {
        self.numeric(); let pixels=image(pixels,width,height,stride);
        assert!(width>=3 && height>=3 && cols>=1 && rows>=1 && (1..=8).contains(&nx) && (1..=8).contains(&ny) && first_cell>=0 && cell_count>=0);
        let total=size(cell_count);
        assert!(size(first_cell).checked_add(total).is_some_and(|n|n<=product(cols,rows)) && features.len()>=product(cell_count,3) && changes.len()>=product(cell_count,2));
        let features=Write::new(features); let changes=Write::new(changes);
        disjoint(&[pixels.region()],&[features.region(),changes.region()]);
        self.dispatch(lane,Operation::Seeds{pixels,width,height,stride,forward,first_cell,cols,rows,nx,ny,features,changes},total,1,deadline)
    }
    /// Sample both flanks for up to 128 tracks, retaining per-sample validity separately.
    pub(crate) fn height_flanks(&mut self, lane:&mut DecodeNumericalLane, pixels:BarryGray, width:i64, height:i64, stride:i64, left_x:f64, left_y:f64, delta_x:f64, delta_y:f64, positions:&[i64], tracks:i64, values:&mut [f64], valid:&mut [i64], deadline:f64) -> bool {
        self.numeric(); let pixels=image(pixels,width,height,stride);
        assert!((0..=128).contains(&tracks)); let total=size(tracks);
        assert!(positions.len()>=total && values.len()>=total*10 && valid.len()>=total*10);
        let positions=Read::new(positions); let values=Write::new(values); let valid=Write::new(valid);
        disjoint(&[pixels.region(),positions.region()],&[values.region(),valid.region()]);
        self.dispatch(lane,Operation::Flanks{pixels,width,height,stride,x:left_x,y:left_y,dx:delta_x,dy:delta_y,positions,values,valid},total,1,deadline)
    }
    /// Compact candidate guards subject to maximum_error while retaining corresponding amplitudes
    /// and geometry. Returns the surviving count, or the algorithm's deadline sentinel.
    pub fn guard_candidates(&mut self, scores:&mut [f64], amplitudes:&mut [f64], positions:&mut [f64], widths:&mut [f64], count:i64, maximum_error:f64, deadline:f64) -> i64 {
        self.numeric();
        assert!((0..=36864).contains(&count) && !maximum_error.is_nan(), "invalid guard candidate layout");
        let total=size(count);
        assert!(scores.len()>=total && amplitudes.len()>=total && positions.len()>=total && widths.len()>=total, "short guard candidate buffers");
        disjoint(&[],&[region(scores.as_ptr(),scores.len()),region(amplitudes.as_ptr(),amplitudes.len()),
            region(positions.as_ptr(),positions.len()),region(widths.as_ptr(),widths.len())]);
        algorithm::barry_core_dn_guard_candidates(scores,amplitudes,positions,widths,count,maximum_error,deadline)
    }
    /// Stably order score indices with caller-provided merge scratch.
    /// NaN scores are rejected; false indicates the original deadline was reached.
    pub fn stable_order(&mut self, scores:&[f64], count:i64, indices:&mut [i64], work:&mut [i64], deadline:f64) -> bool {
        self.numeric(); let n=size(count); assert!(scores.len()>=n && indices.len()>=n && work.len()>=n);
        disjoint(&[region(scores.as_ptr(),scores.len())],&[region(indices.as_ptr(),indices.len()),region(work.as_ptr(),work.len())]);
        for (i,score) in scores[..n].iter().enumerate() {
            if i%256==0 && perf_counter()>=deadline {return false;}
            assert!(!score.is_nan(),"NaN is not supported by stable_order");
        }
        algorithm::barry_core_dn_order(scores,indices,work,count,deadline)
    }
    /// Prepare five threshold/run evidence records from one profile span.
    /// The retained preparation scratch and record borrows cannot be mutated by another wave.
    pub fn run_evidence(&mut self, records:&RecordPool, lane:&mut DecodeNumericalLane, preparation:&mut DecodeEvidencePreparation, profile:&[f64], count:i64, nominal_count:i64, start:i64, stop:i64, inputs:RunInputSlots, run_limit:i64, deadline:f64) -> bool {
        self.numeric();
        assert!((0..=2048).contains(&count) && start>=0 && stop>=start && stop<=count && profile.len()>=size(count) && (1..=2048).contains(&nominal_count) && inputs.len()==5);
        assert!(preparation.ordered.len()>=2048 && preparation.prefix.len()>=2048 && preparation.black.len()>=2048 && preparation.white.len()>=2048,"short evidence preparation storage");
        // All record identities and their complete destination arrays are
        // validated before preparation or cross-thread publication.
        let outputs:[RunOutput;5]=std::array::from_fn(|mode| {
            let handle=inputs.get(records, mode as i64); let mut row=handle.borrow_mut();
            assert!(row.threshold.len()>=2048 && row.runs.len()>=size(run_limit)
                && row.reverse_runs.len()>=size(run_limit) && row.edges.len()>size(run_limit));
            row.complete=false;row.count=0;row.first_black=false;
            RunOutput{threshold:Write::new(&mut row.threshold),runs:Write::new(&mut row.runs),reverse:Write::new(&mut row.reverse_runs),edges:Write::new(&mut row.edges)}
        });
        let mut writes=[(0,0);20];
        for (mode,out) in outputs.iter().enumerate() {
            writes[mode*4..mode*4+4].copy_from_slice(&[out.threshold.region(),out.runs.region(),out.reverse.region(),out.edges.region()]);
        }
        let reads=[region(profile.as_ptr(),profile.len()),region(preparation.ordered.as_ptr(),preparation.ordered.len()),region(preparation.prefix.as_ptr(),preparation.prefix.len()),region(preparation.black.as_ptr(),preparation.black.len()),region(preparation.white.as_ptr(),preparation.white.len())];
        disjoint(&reads,&writes);
        // prepare mutates these owner-only arrays before workers can read them.
        disjoint(&[reads[0]],&reads[1..]);
        let n=stop-start;
        if !preparation.prepare(profile,nominal_count,start,n,deadline) {return false;}
        if preparation.enabled {
            let op=Operation::Runs{profile:Read::new(profile),start,n,black:Read::new(&preparation.black),white:Read::new(&preparation.white),prefix:Read::new(&preparation.prefix),low:preparation.low,high:preparation.high,window:preparation.window,run_limit,outputs};
            if !self.dispatch(lane,op,5,1,deadline) {return false;}
        }
        if perf_counter()>=deadline {return false;}
        let p=self.state.lock();
        for mode in 0..5 {
            let handle=inputs.get(records, mode as i64); let mut row=handle.borrow_mut();
            if preparation.enabled {row.count=p.counts[mode];row.first_black=p.blacks[mode];}
            row.complete=true;
        }
        true
    }
    /// Admit a 50-leaf pattern wave from five evidence records and snapshot requested formats.
    /// Evidence stays borrowed until end_patterns; no overlapping numerical or matrix wave is allowed.
    pub fn begin_patterns(&mut self, records:&RecordPool, wave:&mut DecodeRunWave, inputs:RunInputSlots,
        retail_subtypes:EanUpcSubtypeSet, itf_options:ItfOptions, deadline:f64) {
        let _unwind=PatternUnwind(Arc::clone(&self.state));
        self.numeric(); assert!(inputs.len()==5,"pattern waves require five evidence records");
        assert!(wave.families.len()==50 && wave.thresholds.len()==50 && wave.reverse_flags.len()==50 && wave.counts.len()==50 && wave.first_blacks.len()==50 && wave.states.len()==50 && wave.results.len()==50,"invalid pattern wave layout");
        wave.reset(records);
        let mut states=[COMPLETE;50];
        let mut results=[OwnedResult::EMPTY;50];
        let snapshots=std::array::from_fn(|task| {
            let family=(task/10) as i64;
            if !super::pattern_family_enabled(family,self.requested,itf_options) {
                results[task].complete=true;wave.results.get(records,task as i64).borrow_mut().complete=true;wave.states[task]=COMPLETE as i64;
                return PatternInput {runs:Read::new(&[]),count:0,first_black:false};
            }
            let handle=inputs.get(records, (task%10/2) as i64); let row=handle.borrow();
            assert!(wave.families[task]==(task/10) as i64 && wave.thresholds[task]==(task%10/2) as i64 && wave.reverse_flags[task]==(task%2) as i64,"invalid logical pattern task");
            let valid=row.admits_pattern(family,self.requested,itf_options);
            let first_black=if task%2==1 && row.count%2==0 {!row.first_black} else {row.first_black};
            if valid {
                states[task]=QUEUED; wave.counts[task]=row.count; wave.first_blacks[task]=i64::from(first_black);
            } else {
                results[task].complete=true; wave.results.get(records, task as i64).borrow_mut().complete=true;
            }
            wave.states[task]=states[task] as i64;
            PatternInput {runs:Read::new(if task%2==0 {&row.runs} else {&row.reverse_runs}),count:row.count,first_black}
        });
        *self.pattern=Descriptor {op:Operation::Patterns{inputs:snapshots,retail_subtypes,itf_options},deadline,requested:self.requested,first:0,stop:50,tile:1};
        // The enclosing public call owns the immutable pool membership until drain.
        self.active=true;
        let mut p=self.state.lock(); assert!(p.slot.is_none());
        p.jobs=50;p.pattern=true;p.states[..50].copy_from_slice(&states);p.results=results;
        for rejected in &mut p.itf_rejected {
            if super::has_itf_evidence(rejected) {rejected.clear();}
        }
        ExecutionState::publish(&mut p,BorrowedSlot(&*self.pattern));drop(p);self.state.pool.wake_for(self.state.participants);
    }
    /// Copy terminal states for one family into the public wave; report whether all leaves completed.
    fn publish_family(&self, records:&RecordPool, wave:&mut DecodeRunWave, family:usize) -> bool {
        let p=self.state.lock(); let mut complete=true;
        for id in family*10..family*10+10 {
            wave.states[id]=p.states[id] as i64;
            if p.states[id]==COMPLETE {
                let mut output=wave.results.get(records, id as i64).borrow_mut();
                p.results[id].publish(&mut output);
                if family as i64 == FAMILY_ITF && super::has_itf_evidence(&p.itf_rejected[id%10]) {
                    output.rejected=p.itf_rejected[id%10];
                }
            } else {complete=false;}
        }
        complete
    }
    /// Drive/wait for one of five pattern families and publish completed leaves.
    /// False means the family is incomplete; completed leaves survive deadline expiry.
    pub fn await_patterns(&mut self, records:&RecordPool, caller:&mut DecodePatternLane, wave:&mut DecodeRunWave, family:i64) -> bool {
        let _unwind=PatternUnwind(Arc::clone(&self.state));
        self.require_open();assert!(self.active,"inactive pattern wave");assert!((0..=4).contains(&family),"unknown pattern family");
        let family=size(family);
        loop {
            if let Some((slot,id))=self.state.claim(0,Some(family)) {
                let outcome=catch_unwind(AssertUnwindSafe(|| unsafe {
                    execute_pattern(&self.state,&*slot.0,id,caller,&mut self.result)
                }));
                self.state.finish(id,0,outcome);
            } else {
                let mut p=self.state.lock();
                if !p.states[family*10..family*10+10].iter().any(|&s|s==QUEUED || s==RUNNING) {break;}
                p=self.state.wait(p);drop(p);
            }
        }
        // A fatal in any speculative family must drain the entire borrow,
        // even if this family's barrier has already completed.
        let fatal=self.state.lock().fatal.is_some();
        if fatal {self.state.drain(true);self.state.fatal();}
        self.publish_family(records,wave,family)
    }
    /// Retire the pattern wave and release its evidence borrow.
    /// With cancel_pending, queued leaves are cancelled rather than decoded; completed
    /// results remain publishable. Repeated retirement is harmless when inactive.
    pub fn end_patterns(&mut self, records:&RecordPool, caller:&mut DecodePatternLane, wave:&mut DecodeRunWave, cancel_pending:bool) {
        let _unwind=PatternUnwind(Arc::clone(&self.state));
        self.require_open();if !self.active {return;}
        if !cancel_pending {for family in 0..5 {self.await_patterns(records,caller,wave,family);}}
        self.state.drain(true);
        self.pattern.op=Operation::Vacant;
        self.active=false;
        self.state.fatal();
        for family in 0..5 {self.publish_family(records,wave,family);}
    }
    /// Admit up to 128 matrix jobs using the frame dimensions and original deadline.
    /// Snapshots region/known-source metadata; pixels remain borrowed until wave retirement.
    pub fn begin_matrix(&mut self, records:&RecordPool, wave:&mut MatrixJobWave, pixels:BarryGray, width:i64, height:i64, stride:i64, deadline:f64) {
        let _unwind=PatternUnwind(Arc::clone(&self.state));
        self.numeric();
        assert!((0..=128).contains(&wave.count) && wave.regions.len()==128 && wave.results.len()==128 && wave.states.len()==128 && wave.families.len()==128 && wave.admit_until.len()==128, "invalid matrix wave layout");
        assert!(wave.admit_until.iter().all(|value|!value.is_nan()),"NaN matrix source admission");
        wave.validate_known_sources();
        let known=[region(wave.known_corners.as_ptr(),wave.known_corners.len()),region(wave.known_identities.as_ptr(),wave.known_identities.len()),region(wave.known_warps.as_ptr(),wave.known_warps.len())];
        disjoint(&[],&known);
        let pixels=image(pixels,width,height,stride);
        let count=size(wave.count);
        for id in 0..count {
            assert!((0..=1).contains(&wave.families[id]),"unsupported matrix family");
            let region=wave.regions.get(records, id as i64);let region=region.borrow();
            let output=wave.results.get(records, id as i64);
            assert!(region.corners.len()==8 && output.borrow().corners.len()==8 && output.borrow().qr_warp.len()==98 && output.borrow().dm_payload.len()==4096,"invalid matrix descriptor");
            self.matrix_inputs[id].corners.copy_from_slice(&region.corners);
            self.matrix_inputs[id].family=wave.families[id];
            self.matrix_inputs[id].matrix_rows=region.matrix_rows;
            self.matrix_inputs[id].matrix_columns=region.matrix_columns;
            assert!(self.matrix_inputs[id].corners.iter().all(|x|x.is_finite()),"nonfinite matrix descriptor");
            self.matrix_inputs[id].matrix_size=region.matrix_size;
            self.matrix_inputs[id].qr_subtypes=region.qr_subtypes;
            self.matrix_inputs[id].matrix_origin=region.matrix_origin;
            self.matrix_inputs[id].matrix_polarity=region.matrix_polarity;
            self.matrix_inputs[id].matrix_threshold=region.matrix_threshold;
            self.matrix_inputs[id].matrix_contrast=region.matrix_contrast;
            self.matrix_inputs[id].matrix_error=region.matrix_error;
        }
        for id in 0..count {wave.results.get(records, id as i64).borrow_mut().reset();wave.states[id]=if self.requested.has_qr() || self.requested.has_datamatrix() {QUEUED as i64}else{COMPLETE as i64};}
        // The wave owns this immutable span until end_matrix drains all claims.
        *self.pattern=Descriptor {op:Operation::Matrix{pixels,width,height,stride,inputs:Read::new(&self.matrix_inputs[..]),admit_until:Read::new(&wave.admit_until),known_corners:Read::new(&wave.known_corners),known_identities:Read::new(&wave.known_identities[..]),known_warps:Read::new(&wave.known_warps),known_count:wave.known_count,qr_subtypes:wave.qr_subtypes},deadline,requested:self.requested,first:0,stop:count,tile:1};
        self.matrix_active=true;
        let mut p=self.state.lock();assert!(p.slot.is_none());
        for result in &mut p.matrix_results {result.text.clear();result.complete=false;result.stop_code=0;result.accepted=false;result.published=false;}
        p.jobs=count;p.next=0;p.pattern=false;
        for id in 0..count {p.states[id]=wave.states[id] as u8;if p.states[id]==COMPLETE {p.matrix_results[id].complete=true;}}
        ExecutionState::publish(&mut p,BorrowedSlot(&*self.pattern));drop(p);self.state.pool.wake_for(self.state.participants);
    }
    /// Publish one matrix job state and report whether it is complete.
    fn publish_matrix(&self, records:&RecordPool, wave:&mut MatrixJobWave, id:usize) -> bool {
        let mut p=self.state.lock();wave.states[id]=p.states[id] as i64;
        if p.states[id]!=COMPLETE {return false;}
        let Publication { matrix_results, matrix_payload, .. } = &mut *p;
        matrix_results[id].publish(&mut wave.results.get(records, id as i64).borrow_mut(), &matrix_payload[id * 4096..(id + 1) * 4096]);
        true
    }
    /// Drive/wait for a matrix job and publish only its completed result.
    /// The index must address the active wave. Expiry cancels unclaimed work without
    /// turning a partially written frontend into an accepted result.
    pub fn await_matrix(&mut self, records:&RecordPool, caller:&mut QRFrontend, dm:&mut DataMatrixFrontend, wave:&mut MatrixJobWave, _image:MatrixImage<'_>, index:i64) -> bool {
        // Native claims use the original published borrow, never a replacement
        // image supplied by a later await.
        let _unwind=PatternUnwind(Arc::clone(&self.state));
        self.require_open();assert!(self.matrix_active,"inactive matrix wave");
        assert!(index>=0 && index<wave.count,"invalid matrix job index");let index=size(index);
        loop {
            // Claim only the requested descriptor on the caller. Worker claims
            // remain FIFO and cannot make owner commit depend on completion order.
            let claimed={
                let mut p=self.state.lock();
                if p.fatal.is_some() {None} else if p.states[index]==QUEUED {
                    if perf_counter()>=self.pattern.deadline {p.states[index]=DEADLINE;self.state.completed.notify_one();None}
                    else if !p.metrics.owner_active {None}
                    else {p.states[index]=RUNNING;p.running+=1;Some(p.slot.expect("missing matrix publication"))}
                } else {None}
            };
            if let Some(slot)=claimed {
                let outcome=catch_unwind(AssertUnwindSafe(|| unsafe {
                    execute_matrix(records,&*slot.0,index,caller,dm,&mut self.matrix_scratch,&self.state)
                }));
                self.state.finish(index,0,outcome);
            } else {
                let mut p=self.state.lock();
                if p.fatal.is_some() || !matches!(p.states[index],QUEUED|RUNNING) {break;}
                p=self.state.wait(p);drop(p);
            }
        }
        if self.state.lock().fatal.is_some() {
            self.state.drain(true);self.pattern.op=Operation::Vacant;
            caller.clear_known_sources();self.state.fatal();
        }
        self.publish_matrix(records,wave,index)
    }
    /// Retire all matrix readers before releasing borrowed pixels.
    /// Finishing pending portable jobs requires an image; cancellation needs no image
    /// and does not execute queued recognition. Completed result slots remain in their pools.
    pub fn end_matrix(&mut self, records:&RecordPool, caller:&mut QRFrontend, dm:&mut DataMatrixFrontend, wave:&mut MatrixJobWave, image:Option<MatrixImage<'_>>, cancel_pending:bool) {
        let _unwind=PatternUnwind(Arc::clone(&self.state));
        self.state.require_owner();if !self.matrix_active {return;}
        let outcome=catch_unwind(AssertUnwindSafe(|| {
            if !cancel_pending {
                let image=image.expect("matrix image is required to finish pending jobs");
                for id in 0..wave.count {self.await_matrix(records,caller,dm,wave,image,id);}
            }
        }));
        self.state.drain(true);self.matrix_active=false;
        self.pattern.op=Operation::Vacant;caller.clear_known_sources();
        if let Err(failure)=outcome {std::panic::resume_unwind(failure);}
        self.state.fatal();
        for id in 0..size(wave.count) {self.publish_matrix(records,wave,id);}
    }
    /// Retire pending execution and mark this object closed; subsequent recognition is invalid.
    /// Retained outputs are separate from borrowed input lifetimes.
    pub fn close(&mut self) {
        self.state.require_owner(); self.state.drain(true); self.pattern.op=Operation::Vacant; self.active=false; self.matrix_active=false; self.closed=true;
    }
}
impl Drop for ExecutionClient {fn drop(&mut self){self.close();}}

// Covers owner-side validation/publication panics as well as a leaf failure.
// No generated value is consulted while draining; cleanup cannot reborrow the
// RefCell whose borrow may have caused the original panic.
/// Borrow-scope guard that retires work and poisons execution during unwinding.
pub(crate) struct PatternUnwind(Arc<ExecutionState>);
impl Drop for PatternUnwind {
    /// Retire the scope/resource on every exit, including unwind, before borrowed state can escape.
    fn drop(&mut self) {
        if thread::panicking() {
            self.0.drain(true);
            let mut p=self.0.lock();
            if p.fatal.is_none() {p.fatal=Some("owner decoding borrow scope unwound".into());}
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::algorithm::QRNumerics;

    /// Construct a deterministic affine grayscale plane for tiled sampling checks.
    fn affine_gray_pixels() -> [u8;63] {
        // The borrowed image ends at its last pixel, not at a padded row end.
        let mut pixels=[239;63];
        for y in 0..6 {for x in 0..8 {pixels[y*11+x]=(17*x+11*y) as u8;}}
        pixels
    }

    /// Regression contract: numerical publication requires owner authority and reuses after rejection.
    #[test]
    fn numerical_publication_requires_owner_authority_and_reuses_after_rejection() {
        let owner = ExecutionOwner::new(1);
        let mut records = RecordPool::new();
        let mut numerics = DecodeNumerics::new(&mut records);
        owner.bind_numerics(&mut numerics);
        let mut client = numerics.__barry_execution.take().unwrap();
        let mut lane = DecodeNumericalLane::new();
        let pixels = [37];
        let mut values = [-1.];
        let mut valid = [-1];
        let rejected = catch_unwind(AssertUnwindSafe(|| client.sample_rows(
            &mut lane, BarryGray::new(&pixels), 1, 1, 1, &[0., 0.], &[0., 0.],
            1, 1, &mut values, &mut valid, f64::INFINITY)));
        assert!(rejected.is_err());
        assert_eq!(values, [-1.]);
        assert_eq!(valid, [-1]);
        assert_eq!(owner.execution_info().participants_used, 0);
        owner.with_call(|| assert!(client.sample_rows(
            &mut lane, BarryGray::new(&pixels), 1, 1, 1, &[0., 0.], &[0., 0.],
            1, 1, &mut values, &mut valid, f64::INFINITY)));
        assert_eq!(values, [37.]);
        assert_eq!(valid, [1]);
        assert_eq!(owner.execution_info().participants_used, 1);
        client.close();
    }

    /// Regression contract: sampled rows match unpartitioned global coordinates across tiles.
    #[test]
    fn sampled_rows_match_unpartitioned_global_coordinates_across_tiles() {
        let pixels=affine_gray_pixels();
        let retained=pixels;
        let gray=BarryGray::new(&pixels);
        let mut owner=ExecutionOwner::new(4.min(ExecutionOwner::available_participants()));
        let mut records=RecordPool::new();
        let mut numerics=DecodeNumerics::new(&mut records);
        owner.bind_numerics(&mut numerics);
        let mut client=numerics.__barry_execution.take().expect("bound executor");
        let mut lane=DecodeNumericalLane::new();
        let mut reference_lane=DecodeNumericalLane::new();
        // This internal linear leaf uses pixel-index coordinates; its caller
        // has already converted the public pixel-center convention.
        let origins=[0.,0.,0.75,1.75,5.,3.75];
        let deltas=[0.003,0.0001,-0.001,0.0002,0.002,-0.0001];
        for columns in [1_i64,63,65,257,1023,2048] {
            let total=3*columns as usize;
            let mut values=vec![-99.;total+3];
            let mut known=vec![-8_i64;total+3];
            let mut reference=values.clone();
            let mut reference_known=known.clone();
            reference_lane.sample_span(gray,8,6,11,&origins,&deltas,columns,
                0,total as i64,0,&mut reference,&mut reference_known);
            owner.with_call(|| {
                assert!(client.sample_rows(&mut lane,gray,8,6,11,&origins,&deltas,
                    3,columns,&mut values,&mut known,f64::INFINITY));
            });
            assert_eq!(values,reference,"sample values with {columns} columns");
            assert_eq!(known,reference_known,"observations with {columns} columns");
            assert_eq!(&values[total..],&[-99.;3]);
            assert_eq!(&known[total..],&[-8;3]);
            assert_eq!(values[0],0.);
            assert_eq!(values[columns as usize],32.);
            assert_eq!(values[2*columns as usize],126.25);
            assert_eq!(known[0],1);
        }
        assert_eq!(pixels,retained);
        client.close();
        owner.close();
    }

    /// Regression contract: fused projected sets affine ground truth expiry and reuse.
    #[test]
    fn fused_projected_sets_affine_ground_truth_expiry_and_reuse() {
        let pixels=affine_gray_pixels();
        let gray=BarryGray::new(&pixels);
        let mut numerics=QRNumerics::new();
        let homographies=[1.,0.,1.,0.,1.,0.5,0.,0.,1.,
                          0.5,0.,-1.,0.,2.,0.,0.,0.,1.];
        let offsets=[0,4,7,0,0,0,0,0,0];
        let original=[-1.,0.,0.5,1.5,6.,5.,7.,6.,3.,2.,4.,1.,10.,0.,999.,999.];
        for stride in [0,9] {
            let mut points=original;
            let mut values=[-91.;9];
            let mut known=[-8_i64;9];
            assert!(!numerics.sample_projected_sets(gray.clone(),8,6,11,
                &homographies,stride,&offsets,2,&mut points,&mut values,&mut known,
                f64::NEG_INFINITY));
            assert_eq!(points,original);
            assert_eq!(values,[-91.;9]);
            assert_eq!(known,[-8;9]);
            // Reuse the very same numerics and scratch after an expired call.
            assert!(numerics.sample_projected_sets(gray.clone(),8,6,11,
                &homographies,stride,&offsets,2,&mut points,&mut values,&mut known,
                f64::INFINITY));
            let expected_values=if stride==0 {
                [0.,33.5,165.5,0.,81.5,87.5,0.]
            } else {
                [0.,33.5,165.5,0.,38.5,25.,59.5]
            };
            let expected_known=if stride==0 {[1,1,1,0,1,1,0]} else {[1,1,1,0,1,1,1]};
            let expected_points=if stride==0 {
                [0.,0.5,1.5,2.,7.,5.5,8.,6.5,4.,2.5,5.,1.5,11.,0.5]
            } else {
                [0.,0.5,1.5,2.,7.,5.5,8.,6.5,0.5,4.,1.,2.,4.,0.]
            };
            assert_eq!(&points[..14],&expected_points);
            assert_eq!(&values[..7],&expected_values);
            assert_eq!(&known[..7],&expected_known);
            assert_eq!(&points[14..],&[999.,999.]);
            assert_eq!(&values[7..],&[-91.;2]);
            assert_eq!(&known[7..],&[-8;2]);

            let mut sequential=original;
            let mut reference=[-91.;9];
            let mut reference_known=[-8_i64;9];
            assert!(numerics.project_sets(&homographies,stride,&offsets,2,
                &mut sequential,f64::INFINITY));
            assert!(numerics.sample_points(gray.clone(),8,6,11,&sequential,7,
                &mut reference,&mut reference_known,f64::INFINITY));
            assert_eq!(points,sequential);
            assert_eq!(values,reference);
            assert_eq!(known,reference_known);
        }
    }

    /// Regression contract: fused projected sets empty spans preserve scratch.
    #[test]
    fn fused_projected_sets_empty_spans_preserve_scratch() {
        let pixels=affine_gray_pixels();
        let gray=BarryGray::new(&pixels);
        let mut numerics=QRNumerics::new();
        // Empty leading/trailing sets must neither project nor sample anything.
        let homographies=[f64::NAN;27];
        let mut bank=homographies;
        bank[9..18].copy_from_slice(&[1.,0.,0.,0.,1.,0.,0.,0.,1.]);
        let offsets=[0,0,1,1,0,0,0,0,0];
        let mut points=[7.5,5.5,999.,999.];
        let mut values=[-91.;3];
        let mut known=[-8_i64;3];
        assert!(numerics.sample_projected_sets(gray.clone(),8,6,11,&bank,9,
            &offsets,3,&mut points,&mut values,&mut known,f64::INFINITY));
        assert_eq!(points,[7.5,5.5,999.,999.]);
        assert_eq!(values,[174.,-91.,-91.]);
        assert_eq!(known,[1,-8,-8]);
        for stride in [0,9] {
            let offsets=[0;9];
            let before_points=points;
            let before_values=values;
            let before_known=known;
            assert!(numerics.sample_projected_sets(gray.clone(),8,6,11,
                &homographies,stride,&offsets,3,&mut points,&mut values,&mut known,
                f64::INFINITY));
            assert_eq!(points,before_points);
            assert_eq!(values,before_values);
            assert_eq!(known,before_known);
        }
    }

    /// Regression contract: fused projected sets nonfinite and singular are unknown.
    #[test]
    fn fused_projected_sets_nonfinite_and_singular_are_unknown() {
        let pixels=affine_gray_pixels();
        let gray=BarryGray::new(&pixels);
        let mut numerics=QRNumerics::new();
        let offsets=[0,1,0,0,0,0,0,0,0];
        for (case,homography) in [
            [f64::NAN,0.,0.,0.,1.,0.,0.,0.,1.],
            [1.,0.,f64::INFINITY,0.,1.,0.,0.,0.,1.],
            [1.,0.,0.,0.,1.,0.,1.,0.,1.],
        ].iter().enumerate() {
            let mut points=[-1.,0.,999.,999.];
            let mut values=[-91.;3];
            let mut known=[-8_i64;3];
            assert!(numerics.sample_projected_sets(gray.clone(),8,6,11,
                homography,0,&offsets,1,&mut points,&mut values,&mut known,
                f64::INFINITY));
            match case {
                0 => {assert!(points[0].is_nan());assert_eq!(points[1],0.);}
                1 => {assert_eq!(points[0],f64::INFINITY);assert_eq!(points[1],0.);}
                _ => {assert_eq!(&points[..2],&[-1e12,-1e12]);}
            }
            assert_eq!(values,[0.,-91.,-91.]);
            assert_eq!(known,[0,-8,-8]);
            assert_eq!(&points[2..],&[999.,999.]);
        }
    }

    /// Regression contract: parked lanes complete repeated samples expiry reuse and shutdown.
    #[test]
    fn parked_lanes_complete_repeated_samples_expiry_reuse_and_shutdown() {
        let mut owner=ExecutionOwner::new(4.min(ExecutionOwner::available_participants()));
        let mut records=RecordPool::new();
        let mut numerics=DecodeNumerics::new(&mut records);
        owner.bind_numerics(&mut numerics);
        let mut client=numerics.__barry_execution.take().expect("bound executor");
        let mut lane=DecodeNumericalLane::new();
        let origins=[2.5;256];
        let mut deltas=[0.;256];
        for row in 0..128 {deltas[2*row]=1.;}
        let mut values=[-99.;514];
        let mut valid=[-99;514];
        for level in [17_u8,83,0,255,29,173,17,83] {
            let pixels=[level;64];
            let gray=BarryGray::new(&pixels);
            owner.with_call(|| {
                assert!(client.sample_rows(&mut lane,gray,8,8,8,&origins,&deltas,
                    128,4,&mut values,&mut valid,f64::INFINITY));
            });
            assert!(values[..512].iter().all(|value| *value==f64::from(level)));
            assert!(valid[..512].iter().all(|value| *value==1));
            assert_eq!(&values[512..],&[-99.;2]);
            assert_eq!(&valid[512..],&[-99;2]);
            values.fill(-99.);valid.fill(-99);
            owner.with_call(|| {
                assert!(!client.sample_rows(&mut lane,gray,8,8,8,&origins,&deltas,
                    128,4,&mut values,&mut valid,f64::NEG_INFINITY));
            });
            assert_eq!(values,[-99.;514]);
            assert_eq!(valid,[-99;514]);
        }
        client.close();
        owner.close();
    }

    #[test]
    fn native_matrix_publication_preserves_exact_qr_result_layout() {
        let mut staged = MatrixJobResult::new();
        let mut published = MatrixJobResult::new();
        let mut packed = OwnedMatrixResult::new();
        for (version, size, subtype) in [(1, 21, crate::QrSubtype::Model1),
            (1, 21, crate::QrSubtype::Model2), (1, 11, crate::QrSubtype::MicroQr)] {
            staged.reset();
            staged.complete = true;
            staged.accepted = true;
            staged.qr_version = version;
            staged.qr_size = size;
            staged.qr_subtype = subtype as i64;
            staged.qr_level = 1;
            staged.qr_mask = 2;
            assert!(packed.capture(&mut staged, &mut []));
            packed.publish(&mut published, &[]);
            assert!(published.complete && published.accepted);
            assert_eq!(published.qr_identity(), staged.qr_identity());
            assert_eq!((published.qr_level, published.qr_mask), (1, 2));
        }
        staged.reset();
        staged.complete = true;
        assert!(packed.capture(&mut staged, &mut []));
        packed.publish(&mut published, &[]);
        assert!(published.complete && !published.accepted);
        assert_eq!(published.qr_identity(), QrSourceIdentity::EMPTY);
    }

    /// Regression contract: matrix transport retains original publication and supports pixel free cancel.
    #[test]
    fn matrix_transport_retains_original_publication_and_supports_pixel_free_cancel() {
        let mut owner=ExecutionOwner::new(1);
        let mut records=RecordPool::new();
        let mut numerics=DecodeNumerics::new(&mut records);
        owner.bind_numerics(&mut numerics);
        let mut client=numerics.__barry_execution.take().expect("bound executor");
        let pixels=[255_u8];
        let image=MatrixImage {pixels:BarryGray::new(&pixels),width:1,height:1,stride:1};
        // Deliberately unusable as input: native awaits must keep using the
        // original publication rather than consulting this transport.
        let replacement=MatrixImage {pixels:BarryGray::new(&[]),width:0,height:0,stride:0};
        owner.with_call(|| {
            numerics.matrix_wave.reset(&records,1);
            numerics.matrix_wave.admit_until[0]=f64::NEG_INFINITY;
            client.begin_matrix(&records,&mut numerics.matrix_wave,image.pixels,1,1,1,f64::INFINITY);
            match client.pattern.op {
                Operation::Matrix {pixels:borrowed,..} => {
                    assert_eq!(borrowed.ptr,pixels.as_ptr());
                    assert_eq!(borrowed.len,pixels.len());
                },
                _ => panic!("missing original matrix image"),
            }
            assert!(client.await_matrix(&records,&mut numerics.matrix_lane,&mut numerics.datamatrix_lane,
                &mut numerics.matrix_wave,replacement,0));
            let result=numerics.matrix_wave.results.get(&records,0).borrow();
            assert!(result.complete);
            assert_eq!(result.stop_code,3);
            drop(result);
            client.end_matrix(&records,&mut numerics.matrix_lane,&mut numerics.datamatrix_lane,
                &mut numerics.matrix_wave,None,true);
            assert!(client.state.lock().slot.is_none());
        });
        owner.with_call(|| {
            numerics.matrix_wave.reset(&records,1);
            client.begin_matrix(&records,&mut numerics.matrix_wave,image.pixels,1,1,1,f64::NEG_INFINITY);
            assert!(!client.await_matrix(&records,&mut numerics.matrix_lane,&mut numerics.datamatrix_lane,
                &mut numerics.matrix_wave,image,0));
            client.end_matrix(&records,&mut numerics.matrix_lane,&mut numerics.datamatrix_lane,
                &mut numerics.matrix_wave,None,true);
            assert_eq!(numerics.matrix_wave.states[0],DEADLINE as i64);
        });
        owner.with_call(|| {
            numerics.matrix_wave.reset(&records,1);
            client.begin_matrix(&records,&mut numerics.matrix_wave,image.pixels,1,1,1,f64::INFINITY);
            client.end_matrix(&records,&mut numerics.matrix_lane,&mut numerics.datamatrix_lane,
                &mut numerics.matrix_wave,None,true);
            assert_eq!(numerics.matrix_wave.states[0],CANCELLED as i64);
            assert!(!numerics.matrix_wave.results.get(&records,0).borrow().complete);
        });
        owner.with_call(|| {
            numerics.matrix_wave.reset(&records,1);
            client.begin_matrix(&records,&mut numerics.matrix_wave,image.pixels,1,1,1,f64::NEG_INFINITY);
            client.end_matrix(&records,&mut numerics.matrix_lane,&mut numerics.datamatrix_lane,
                &mut numerics.matrix_wave,Some(image),false);
            assert_eq!(numerics.matrix_wave.states[0],DEADLINE as i64);
        });
        client.close();
        owner.close();
    }

    /// Regression contract: matrix missing completion image drains and poisons original publication.
    #[test]
    fn matrix_missing_completion_image_drains_and_poisons_original_publication() {
        let mut owner=ExecutionOwner::new(1);
        let mut records=RecordPool::new();
        let mut numerics=DecodeNumerics::new(&mut records);
        owner.bind_numerics(&mut numerics);
        let mut client=numerics.__barry_execution.take().expect("bound executor");
        let pixels=[255_u8];
        let outcome=catch_unwind(AssertUnwindSafe(|| owner.with_call(|| {
            numerics.matrix_wave.reset(&records,1);
            client.begin_matrix(&records,&mut numerics.matrix_wave,BarryGray::new(&pixels),1,1,1,f64::INFINITY);
            client.end_matrix(&records,&mut numerics.matrix_lane,&mut numerics.datamatrix_lane,
                &mut numerics.matrix_wave,None,false);
        })));
        assert!(outcome.is_err());
        assert!(!client.matrix_active);
        assert!(matches!(client.pattern.op,Operation::Vacant));
        {
            let state=client.state.lock();
            assert!(state.slot.is_none());
            assert_eq!(state.running,0);
            assert!(state.fatal.is_some());
        }
        client.close();
        owner.close();
    }

    /// Regression contract: numerical drain does not cancel separate frame source authority.
    #[test]
    fn numerical_drain_does_not_cancel_separate_frame_source_authority() {
        struct Reader(Arc<Mutex<Option<u8>>>);
        impl FrameTask for Reader {fn run(&mut self,image:MatrixImage<'_>,_deadline:f64,_requested:SymbologySet) {*self.0.lock().unwrap()=Some(image.pixels.as_slice()[0]);}}
        let mut owner=ExecutionOwner::new(1);
        let mut records=RecordPool::new();let mut numerics=DecodeNumerics::new(&mut records);
        owner.bind_numerics(&mut numerics);let mut client=numerics.__barry_execution.take().unwrap();
        let mut lane=DecodeNumericalLane::new();
        let sources=owner.frame_client();let output=Arc::new(Mutex::new(None));
        let task:FrameTaskHandle=Arc::new(Mutex::new(Reader(Arc::clone(&output))));
        let pixels=[37];let image=MatrixImage {pixels:BarryGray::new(&pixels),width:1,height:1,stride:1};
        owner.with_frame(image,f64::INFINITY,SymbologySet::ALL,crate::options::FrameMode::Scan,|| {
            assert!(sources.submit(task,FramePriority::Source));
            let mut values=[0.];let mut valid=[0];
            assert!(client.sample_rows(&mut lane,image.pixels,1,1,1,&[0.,0.],&[0.,0.],1,1,&mut values,&mut valid,f64::INFINITY));
            assert_eq!(values,[37.]);assert_eq!(valid,[1]);assert_eq!(*output.lock().unwrap(),None);
            assert!(sources.drive());assert_eq!(*output.lock().unwrap(),Some(37));
        });
        client.close();owner.close();
    }

    /// Regression contract: binding preserves preconfigured symbologies and later updates.
    #[test]
    fn binding_preserves_preconfigured_symbologies_and_later_updates() {
        let mut owner=ExecutionOwner::new(1);
        let mut records=RecordPool::new();let mut numerics=DecodeNumerics::new(&mut records);
        let requested=SymbologySet::EMPTY.with(crate::options::Symbology::Code39);
        numerics.set_symbologies(requested,EanUpcSubtypeSet::ALL,ItfOptions::default());owner.bind_numerics(&mut numerics);
        let client=numerics.__barry_execution.as_ref().unwrap();
        assert_eq!(client.requested,requested);assert_eq!(client.pattern.requested,requested);
        numerics.set_symbologies(SymbologySet::EMPTY,EanUpcSubtypeSet::ALL,ItfOptions::default());
        assert_eq!(numerics.__barry_execution.as_ref().unwrap().requested,SymbologySet::EMPTY);
        owner.close();
    }

    #[test]
    fn itf_iata_native_wave_preserves_long_runs_and_rejected_bodies() {
        use crate::options::{ItfSubtype, ItfSubtypeSet, Symbology};
        let owner=ExecutionOwner::new(2.min(ExecutionOwner::available_participants()));
        let mut records=RecordPool::new();
        let inputs=algorithm::decode_run_inputs(&mut records);
        let mut numerics=DecodeNumerics::new(&mut records);
        let requested=SymbologySet::EMPTY.with(Symbology::Itf).with(Symbology::Code128);
        let iata=ItfSubtypeSet::EMPTY.with(ItfSubtype::Iata2Of5);
        let bounded=ItfOptions::new(iata,None,Some(80)).unwrap();
        let unbounded=ItfOptions::new(iata,None,None).unwrap();
        owner.bind_numerics(&mut numerics);

        for (digits, options, accepted) in [(79,unbounded,true),(80,unbounded,true),
            (81,bounded,false),(81,unbounded,true)]
        {
            let mut profile=super::super::iata_profile(digits);
            let reversed=digits==80;
            if reversed {profile.reverse();}
            let count=profile.len() as i64;
            numerics.set_symbologies(requested,EanUpcSubtypeSet::ALL,options);
            owner.with_call(|| {
                assert!(numerics.run_evidence(&records,&profile,count,count,0,count,inputs,f64::INFINITY));
                assert_eq!(inputs.get(&records,2).borrow().count,(digits as i64)*10+9);
                numerics.begin_patterns(&records,inputs,f64::INFINITY);
                assert_eq!(numerics.wave.counts[14],if digits<=79 {799} else {0});
                assert!(numerics.await_patterns(&records,FAMILY_ITF));
                numerics.end_patterns(&records,true);
            });
            let result=numerics.wave.results.get(&records,44+i64::from(reversed)).borrow();
            assert!(result.complete);
            assert_eq!(result.accepted,accepted);
            if accepted {
                assert_eq!(result.symbology,"IATA_2_OF_5");
                assert_eq!(result.text,"0".repeat(digits));
                assert!(!super::super::has_itf_evidence(&result.rejected));
            } else {
                assert!(result.text.is_empty());
                assert!(!result.rejected.as_slice().is_empty());
            }
        }
    }
}
