// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Exercise real family frontends/decoders with controlled scheduling order.
//!
//! These regressions distinguish copied output from borrowed source work: prefix
//! watermarks, not wall-clock arrival, govern commits; cancellation drains readers
//! without discarding independent completed payloads or renewing admission time.
use super::*;
use crate::execution::ExecutionOwner;
use crate::pdf417::test_images::{Raster, VECTORS};
use crate::Symbology;

/// Borrow test raster bytes with the original dimensions and row stride.
fn view(image: &Raster) -> MatrixImage<'_> {
    MatrixImage { pixels: BarryGray::new(&image.pixels), width: image.width as i64,
        height: image.height as i64, stride: image.stride as i64 }
}

/// Actor transport must be `Send` through exclusive ownership, without making
/// record cells shared concurrently or adding an unsafe trait implementation.
#[test]
fn private_actors_are_structurally_send_without_shared_records() {
    // Compile-time trait bound only; it constructs or transfers no record.
    fn send<T: Send>() {}
    send::<Actor>();
    send::<RecordPool>();
    send::<SourceActors>();
}

/// Verify full/Compact/Micro PDF bytes and metadata survive bounded mailbox
/// backpressure; independent equal payloads remain separate physical results.
/// Retirement/selection reset must leave no old geometry or accounting visible.
#[test]
fn stacked_stream_transports_bytes_metadata_and_independent_equal_payloads() {
    let owner = ExecutionOwner::new(1);
    let mut image = Raster::new(1000, 720);
    let bodies = [image.pdf(0, 48, 64), image.pdf(1, 520, 80), image.pdf(2, 96, 350)];
    let requested = SymbologySet::EMPTY.with(Symbology::Pdf417);
    let mut records = RecordPool::new();
    let mut decoder = RegionDecoderKernel::new(&mut records);
    decoder.set_symbologies(requested.into());
    let mut sources = SourceActors::new();
    sources.attach(owner.frame_client());
    owner.with_frame(view(&image), f64::INFINITY, requested, FrameMode::Scan, || {
        sources.begin(FrameMode::Scan, requested.into());
        for body in &bodies { sources.seed_pdf417(body.corners); }
        let mut saw_backpressure = false;
        for _ in 0..200_000 {
            if let Some(family) = sources.advance(false, false, None) {
                assert_eq!(family, 2);
                // A finished independent result occupies the actor's sole result
                // slot. Not retiring it must not overwrite it or advance the
                // source, even though the executor remains driveable.
                if !saw_backpressure {
                    let before = {
                        let actor = sources.actors[2].as_ref().unwrap().lock().unwrap();
                        (actor.cursor, actor.count, actor.stop)
                    };
                    for _ in 0..8 {
                        assert_eq!(sources.advance(false, false, None), Some(2));
                        sources.drive();
                    }
                    let actor = sources.actors[2].as_ref().unwrap().lock().unwrap();
                    assert_eq!((actor.cursor, actor.count, actor.stop), before);
                    drop(actor);
                    saw_backpressure = true;
                }
                sources.commit(family, &records, &mut decoder, view(&image), 32);
            }
            if sources.finished() { break; }
            sources.drive();
        }
        assert!(sources.finished(), "source rounds did not terminate");
        sources.drain_completed(&records, &mut decoder, view(&image), 32, f64::INFINITY);
        sources.retire();
        assert!(saw_backpressure);
        assert_eq!(decoder.count, 3, "separate identical PDF payloads must survive");
        for (index, expected) in VECTORS[..3].iter().enumerate() {
            let mut matches = 0;
            for output in 0..decoder.count {
                let record = decoder.slots.get(&records, output).borrow();
                let metadata = record.pdf417.as_deref().unwrap();
                if metadata.variant != expected.variant { continue; }
                assert_eq!(&metadata.payload[..metadata.payload_len], expected.payload);
                assert_eq!(metadata.rows, expected.rows);
                assert_eq!(metadata.columns, expected.columns);
                assert_eq!(metadata.error_correction_level, expected.ecc);
                assert_eq!(metadata.error_correction_codewords, expected.check_words);
                assert_eq!(metadata.eci, expected.eci);
                let corners = std::array::from_fn(|axis| record.corners[axis]);
                assert!(crate::pdf417::test_images::body_iou(&corners, &bodies[index]) >= 0.80);
                if index == 2 { assert!(!metadata.has_text); assert!(record.text.is_empty()); }
                matches += 1;
            }
            assert_eq!(matches, 1);
        }
    });
    let metrics = owner.execution_info();
    assert_eq!(metrics.participants_used, 1);
    assert_eq!(metrics.peak_participants, 1);
    assert!(owner.localization_ms().unwrap() > 0.);
    // Selection reset runs outside any image root. It must not dispatch/drain
    // an old frame or publish old pending candidates on the next call.
    sources.clear();
    assert_eq!(sources.published, [0; FAMILIES]);
    assert_eq!(sources.visible, [0; FAMILIES]);
    owner.reset_call_metrics();
    assert_eq!(owner.execution_info().participants_used, 0);
    assert_eq!(owner.execution_info().peak_participants, 0);
    assert_eq!(owner.localization_ms(), Some(0.));
}

/// Real decoding must leave a paused QR source's finder/admission cursors intact,
/// proving its decoder owns a separate scratch pool rather than aliased records.
#[test]
fn real_qr_decoder_cannot_reset_paused_private_qr_source() {
    let owner = ExecutionOwner::new(1);
    let mut image = Raster::new(640, 480);
    image.qr(160, 160);
    let requested = SymbologySet::EMPTY.with(Symbology::QrCode);
    let mut actor = Actor::new(1);
    actor.client = Some(owner.frame_client());
    owner.with_frame(view(&image), f64::INFINITY, requested, FrameMode::Scan, || {
        actor.reset(requested.into());
        for _ in 0..100_000 {
            actor.work = Work::Source;
            actor.run(view(&image), f64::INFINITY, requested);
            if actor.count > 0 || actor.source_done { break; }
        }
        assert!(actor.count > 0, "independent QR source did not publish its writer fixture");
        let fingerprint = match &actor.source {
            Source::Qr(qr) => (qr.count, qr.finder_count, qr.processed_finders,
                qr.source_pass, qr.cut_axis, qr.cut_outer, qr.cut_index),
            _ => unreachable!(),
        };
        actor.work = Work::Decode;
        actor.run(view(&image), f64::INFINITY, requested);
        match &actor.decoder {
            Decoder::Matrix { result, .. } => {
                assert!(result.borrow().accepted);
                assert_eq!(result.borrow().text, "000123456789");
            }
            _ => unreachable!(),
        }
        match &actor.source {
            Source::Qr(qr) => assert_eq!(fingerprint, (qr.count, qr.finder_count,
                qr.processed_finders, qr.source_pass, qr.cut_axis, qr.cut_outer, qr.cut_index)),
            _ => unreachable!(),
        }
        actor.cursor += 1;
        actor.work = Work::Source;
        actor.run(view(&image), f64::INFINITY, requested);
        assert!(actor.count >= fingerprint.0 as usize);
    });
}

/// A genuinely finished later QR output stays hidden behind an earlier DM
/// watermark until that source opportunity closes, even if it yielded no body.
#[test]
fn reverse_finished_qr_waits_for_the_real_earlier_source_watermark() {
    let owner = ExecutionOwner::new(1);
    let mut image = Raster::new(640, 480);
    image.qr(160, 160);
    let requested = SymbologySet::EMPTY.with(Symbology::QrCode).with(Symbology::DataMatrix);
    let mut sources = SourceActors::new();
    sources.attach(owner.frame_client());
    let mut records = RecordPool::new();
    let mut decoder = RegionDecoderKernel::new(&mut records);
    decoder.set_symbologies(requested.into());
    owner.with_frame(view(&image), f64::INFINITY, requested, FrameMode::Scan, || {
        sources.begin(FrameMode::Scan, requested.into());
        // Hold the earlier DM quantum's exclusive lease while the later QR
        // actor performs genuine source localization and decoding first.
        sources.actors[0].as_ref().unwrap().lock().unwrap().work = Work::Source;
        {
            let mut qr = sources.actors[1].as_ref().unwrap().lock().unwrap();
            for _ in 0..100_000 {
                qr.work = Work::Source;
                qr.run(view(&image), f64::INFINITY, requested);
                if qr.count > 0 || qr.source_done { break; }
            }
            assert!(qr.count > 0);
        }
        assert_eq!(sources.advance(false, false,
            Some((&records, &mut decoder, view(&image), f64::INFINITY))), None);
        assert!(sources.drive_ready());
        assert_eq!(sources.advance(false, false,
            Some((&records, &mut decoder, view(&image), f64::INFINITY))), None,
            "later decoding bypassed an open earlier watermark");
        {
            let qr = sources.actors[1].as_ref().unwrap().lock().unwrap();
            assert_eq!(qr.work, Work::DecodeFinished);
            match &qr.decoder { Decoder::Matrix { result, .. } => assert!(result.borrow().accepted), _ => unreachable!() }
        }
        {
            let mut dm = sources.actors[0].as_ref().unwrap().lock().unwrap();
            // A genuine paused source opportunity closes an empty watermark;
            // it does not assert that the unrelated source is exhausted.
            dm.advance_source(view(&image), f64::INFINITY, perf_counter() - 1.);
            dm.work = Work::SourceFinished;
            assert_eq!(dm.count, 0);
        }
        assert_eq!(sources.advance(false, false,
            Some((&records, &mut decoder, view(&image), f64::INFINITY))), Some(1));
        assert!(sources.visible[1] > 0);
        sources.retire();
    });
}

/// Supplied-geometry mode must not start whole-image actors or localization
/// accounting merely because family implementations and execution exist.
#[test]
fn supplied_mode_never_starts_private_source_frontends() {
    let owner = ExecutionOwner::new(1);
    let mut sources = SourceActors::new();
    sources.attach(owner.frame_client());
    let image = Raster::new(1, 1);
    owner.with_frame(view(&image), f64::INFINITY, SymbologySet::ALL,
        FrameMode::DecodeRegions, || {
            sources.begin(FrameMode::DecodeRegions, SymbologySet::ALL.into());
            assert_eq!(sources.advance(false, false, None), None);
            sources.drive();
            assert!(sources.finished());
            for actor in sources.actors.iter().flatten() {
                let actor = actor.lock().unwrap();
                assert!(!actor.started);
                assert_eq!(actor.count, 0);
                assert_eq!(actor.work, Work::Idle);
            }
            sources.retire();
        });
    assert_eq!(owner.localization_ms(), Some(0.));
}

/// Pending learned views keep owner priority over speculative source work in
/// both scan/localize modes; the source must still run once those views finish.
#[test]
fn pending_learned_views_do_not_steal_speculative_source_work() {
    use super::super::{LocalizationCoordinator, LINEAR_VIEW};
    let owner = ExecutionOwner::new(1);
    let image = Raster::new(32, 32);
    let requested = SymbologySet::EMPTY.with(Symbology::Code39).with(Symbology::DataMatrix);
    let mut records = RecordPool::new();
    let mut decoder = RegionDecoderKernel::new(&mut records);
    decoder.set_symbologies(requested.into());
    let mut search = LocalizationCoordinator::new(&mut records);
    search.attach_sources(owner.frame_client());
    for mode in [FrameMode::Scan, FrameMode::Localize] {
        search.set_symbologies(requested.into());
        search.start(f64::INFINITY, 32);
        owner.with_frame(view(&image), f64::INFINITY, requested, mode, || {
            search.begin_sources(mode);
            for done in [false, true] {
                assert_eq!(search.advance(&records, BarryGray::new(&image.pixels),
                    image.width as i64, image.height as i64, image.stride as i64,
                    Some(&mut decoder)), LINEAR_VIEW);
                let source = search.sources.actors[0].as_ref().unwrap().lock().unwrap();
                assert!(!source.started, "an admitted source displaced pending owner work");
                assert_eq!(source.work, Work::Source);
                drop(source);
                search.accept_linear(&records, search.linear_regions, 0, 0, done, 0.);
            }
            // Once the owner has no learned view left, source work must still
            // run and finish rather than being dropped to manufacture speed.
            for _ in 0..16 {
                search.advance(&records, BarryGray::new(&image.pixels),
                    image.width as i64, image.height as i64, image.stride as i64,
                    Some(&mut decoder));
                if search.sources.finished() { break; }
            }
            assert!(search.sources.finished());
            let source = search.sources.actors[0].as_ref().unwrap().lock().unwrap();
            assert!(source.started && source.source_done);
            drop(source);
            search.sources.retire();
        });
    }
}

/// Exhausting an original QR/DM opportunity must preserve distinct work-limit/
/// resumable behavior while ample original caller time remains.
#[test]
fn original_source_share_does_not_become_the_call_deadline() {
    let owner = ExecutionOwner::new(1);
    let image = Raster::new(32, 32);
    let requested = SymbologySet::EMPTY.with(Symbology::QrCode).with(Symbology::DataMatrix);
    let now = perf_counter();
    let deadline = now + 120.;
    // A completed original four-opportunity share, with ample caller budget
    // still available. QR reports its original work limit; DM remains resumable.
    let admit_until = matrix_admit_until(now - 120., deadline, 4);
    let mut qr = Actor::new(1);
    let mut dm = Actor::new(0);
    qr.client = Some(owner.frame_client());
    dm.client = Some(owner.frame_client());
    owner.with_frame(view(&image), deadline, requested, FrameMode::Scan, || {
        qr.reset(requested.into());
        dm.reset(requested.into());
        qr.advance_source(view(&image), deadline, admit_until);
        assert!(qr.source_done);
        assert_eq!(qr.stop, 3);
        assert_eq!(qr.count, 0);
        dm.advance_source(view(&image), deadline, admit_until);
        assert!(!dm.source_done);
        assert_eq!(dm.stop, 0);
        dm.advance_source(view(&image), deadline, deadline);
        assert!(dm.source_done);
        assert_eq!(dm.stop, 0);
        assert!(perf_counter() < deadline, "a source opportunity restarted or exhausted the call clock");
    });
}

/// Preferred DM evidence is routing, not permission to disable an enabled QR
/// alternate; transport the actual QR source body through the DM actor decoder.
#[test]
fn source_decoder_keeps_the_original_alternate_matrix_pass() {
    let owner = ExecutionOwner::new(1);
    let mut image = Raster::new(640, 480);
    image.qr(160, 160);
    let requested = SymbologySet::EMPTY.with(Symbology::QrCode).with(Symbology::DataMatrix);
    let mut source = Actor::new(1);
    let mut decoder = Actor::new(0);
    source.client = Some(owner.frame_client());
    owner.with_frame(view(&image), f64::INFINITY, requested, FrameMode::Scan, || {
        source.reset(requested.into());
        for _ in 0..100_000 {
            source.advance_source(view(&image), f64::INFINITY, f64::INFINITY);
            if source.count > 0 || source.source_done { break; }
        }
        assert!(source.count > 0);
        decoder.reset(requested.into());
        decoder.candidates[0] = source.candidates[0];
        decoder.candidates[0].rows = 10;
        decoder.candidates[0].columns = 10;
        decoder.count = 1;
        decoder.decode(view(&image), f64::INFINITY, requested);
        let Decoder::Matrix { result, .. } = &decoder.decoder else { unreachable!() };
        let result = result.borrow();
        assert!(result.complete && result.accepted);
        assert_eq!(result.family, 0, "preferred DM evidence must not disable the configured QR pass");
        assert_eq!(result.text, "000123456789");
    });
}

/// Cache/admission must suppress only the same physical QR proposal and copy its
/// exact known model, while decoding another body with identical payload text.
#[test]
fn owner_qr_cache_filters_only_the_same_body_and_preserves_an_independent_payload() {
    let owner = ExecutionOwner::new(1);
    let mut image = Raster::new(1000, 480);
    image.qr(160, 160);
    image.qr(640, 160);
    let requested = SymbologySet::EMPTY.with(Symbology::QrCode);
    let mut records = RecordPool::new();
    let mut decoder = RegionDecoderKernel::new(&mut records);
    decoder.set_symbologies(requested.into());
    let mut actor = Actor::new(1);
    actor.client = Some(owner.frame_client());
    owner.with_frame(view(&image), f64::INFINITY, requested, FrameMode::Scan, || {
        actor.reset(requested.into());
        for _ in 0..100_000 {
            actor.advance_source(view(&image), f64::INFINITY, f64::INFINITY);
            if actor.count >= 2 || actor.source_done { break; }
        }
        assert!(actor.count >= 2, "writer fixtures did not expose two independent source bodies");
        actor.decode(view(&image), f64::INFINITY, requested);
        let first = actor.candidates[0].corners;
        let Decoder::Matrix { result, .. } = &actor.decoder else { unreachable!() };
        assert!(result.borrow().accepted);
        decoder.commit_source_matrix(&records, result, &first,
            image.width as i64, image.height as i64, 32);
        assert_eq!(decoder.count, 1);
        assert!(decoder._source_read(&first), "remember the admitted proposal, not just refined output corners");
        actor.prepare_decode(&records, &mut decoder, view(&image), f64::INFINITY, 1);
        assert!(!actor.decode_eligible[0], "the original same-body predicate must precede private decoding");
        let independent = (1..actor.count).find(|&index| actor.decode_eligible[index])
            .expect("a separate body with identical payload was suppressed");
        let Decoder::Matrix { known, .. } = &actor.decoder else { unreachable!() };
        let committed = decoder.slots.get(&records, 0).borrow();
        assert_eq!(known.count, 1);
        assert_eq!(&known.corners[..8], &committed.corners[..8]);
        assert_eq!(known.identities[0], committed.qr_identity());
        assert_eq!(&known.warps[..98], &committed.qr_warp[..98]);
        drop(committed);
        actor.cursor = independent;
        actor.decode(view(&image), f64::INFINITY, requested);
        let Decoder::Matrix { result, .. } = &actor.decoder else { unreachable!() };
        assert!(result.borrow().accepted);
        assert_eq!(result.borrow().text, "000123456789");
        decoder.commit_source_matrix(&records, result, &actor.candidates[independent].corners,
            image.width as i64, image.height as i64, 32);
        assert_eq!(decoder.count, 2);
    });
}

/// Obtain genuine source candidates under an active frame, stopping only after
/// the requested count or frontend exhaustion; no decoder output is fabricated.
fn qr_source_candidates(owner: &ExecutionOwner, image: &Raster, requested: SymbologySet, minimum: usize) -> Actor {
    let mut source = Actor::new(1);
    source.client = Some(owner.frame_client());
    source.reset(requested.into());
    for _ in 0..100_000 {
        source.advance_source(view(image), f64::INFINITY, f64::INFINITY);
        if source.count >= minimum || source.source_done { break; }
    }
    assert!(source.count >= minimum, "writer fixture did not expose its independent QR sources");
    source
}

/// Return the first real QR proposal for deterministic retirement scenarios.
fn first_qr_source(owner: &ExecutionOwner, image: &Raster, requested: SymbologySet) -> Candidate {
    qr_source_candidates(owner, image, requested, 1).candidates[0]
}

/// Both arrival orders must reapply canonical same-body admission and preserve
/// the earlier committed residual, rather than letting speculative timing win.
#[test]
fn canonical_retirement_rechecks_same_body_admission_in_both_arrival_orders() {
    let owner = ExecutionOwner::new(1);
    let mut image = Raster::new(640, 480);
    image.qr(160, 160);
    let requested = SymbologySet::EMPTY.with(Symbology::QrCode).with(Symbology::DataMatrix);
    owner.with_frame(view(&image), f64::INFINITY, requested, FrameMode::Scan, || {
        let candidate = first_qr_source(&owner, &image, requested);
        for later_finishes_first in [true, false] {
            let mut records = RecordPool::new();
            let mut decoder = RegionDecoderKernel::new(&mut records);
            decoder.set_symbologies(requested.into());
            let mut sources = SourceActors::new();
            sources.attach(owner.frame_client());
            sources.begin(FrameMode::Scan, requested.into());
            {
                let mut earlier = sources.actors[0].as_ref().unwrap().lock().unwrap();
                earlier.candidates[0] = candidate;
                earlier.candidates[0].size = 0;
                earlier.candidates[0].rows = 10;
                earlier.candidates[0].columns = 10;
                earlier.count = 1;
                earlier.source_done = true;
                earlier.decode(view(&image), f64::INFINITY, requested);
                earlier.work = Work::DecodeFinished;
                let Decoder::Matrix { result, .. } = &earlier.decoder else { unreachable!() };
                assert!(result.borrow().accepted, "earlier alternate QR pass did not decode");
            }
            {
                let mut later = sources.actors[1].as_ref().unwrap().lock().unwrap();
                later.candidates[0] = candidate;
                later.count = 1;
                later.source_done = true;
                if later_finishes_first {
                    later.prepare_decode(&records, &mut decoder, view(&image), f64::INFINITY, 1);
                    later.decode(view(&image), f64::INFINITY, requested);
                    later.work = Work::DecodeFinished;
                    let Decoder::Matrix { result, .. } = &later.decoder else { unreachable!() };
                    assert!(result.borrow().accepted);
                }
            }
            sources.commit(0, &records, &mut decoder, view(&image), 32);
            let original_fit = decoder.slots.get(&records, 0).borrow().fit_error;
            if !later_finishes_first {
                let mut later = sources.actors[1].as_ref().unwrap().lock().unwrap();
                later.prepare_decode(&records, &mut decoder, view(&image), f64::INFINITY, 1);
                assert!(!later.decode_eligible[0]);
                assert!(!later.decode_admitted[0], "an ineligible proposal is not an admitted job");
                let Decoder::Matrix { result, .. } = &mut later.decoder else { unreachable!() };
                result.get_mut().reset();
                result.get_mut().complete = true;
                later.work = Work::DecodeFinished;
            }
            assert_eq!(sources.advance(false, false,
                Some((&records, &mut decoder, view(&image), f64::INFINITY))), Some(1));
            {
                let later = sources.actors[1].as_ref().unwrap().lock().unwrap();
                assert!(!later.decode_eligible[0], "arrival timing bypassed the canonical same-body predicate");
                let Decoder::Matrix { result, .. } = &later.decoder else { unreachable!() };
                assert!(result.borrow().complete && !result.borrow().accepted);
            }
            sources.commit(1, &records, &mut decoder, view(&image), 32);
            assert_eq!(decoder.count, 1);
            assert_eq!(decoder.slots.get(&records, 0).borrow().fit_error, original_fit);
            sources.retire();
        }
    });
}

/// Generic QR assembly must replay after exact known-model/warp changes, retaining
/// its original admission cutoff. Expired finalization must discard stale output
/// without starting a new borrowed reader or copying fresh dependencies.
#[test]
fn changed_known_qr_model_replays_generic_assembly_without_restarting_admission() {
    let owner = ExecutionOwner::new(1);
    let mut image = Raster::new(1000, 480);
    image.qr(160, 160);
    image.qr(640, 160);
    let requested = SymbologySet::EMPTY.with(Symbology::QrCode);
    let mut records = RecordPool::new();
    let mut decoder = RegionDecoderKernel::new(&mut records);
    decoder.set_symbologies(requested.into());
    let candidate = owner.with_frame(view(&image), f64::INFINITY, requested, FrameMode::Scan,
        || first_qr_source(&owner, &image, requested));
    let deadline = perf_counter() + 120.;
    owner.with_frame(view(&image), deadline, requested, FrameMode::Scan, || {
        let mut earlier = Actor::new(1);
        earlier.candidates[0] = candidate;
        earlier.count = 1;
        earlier.decode(view(&image), deadline, requested);
        let mut later = Actor::new(0);
        later.candidates[0] = candidate;
        later.candidates[0].corners = [96., 96., 820., 96., 820., 330., 96., 330.];
        later.candidates[0].bounds = [96, 96, 820, 330];
        later.candidates[0].size = 0;
        later.candidates[0].rows = 10;
        later.candidates[0].columns = 10;
        later.count = 1;
        later.prepare_decode(&records, &mut decoder, view(&image), deadline, 1);
        later.decode(view(&image), deadline, requested);
        let mut expired = Actor::new(0);
        expired.candidates[0] = later.candidates[0];
        expired.count = 1;
        expired.prepare_decode(&records, &mut decoder, view(&image), deadline, 1);
        expired.decode(view(&image), deadline, requested);
        assert!(later.decode_used_known, "generic finder assembly did not record its catalog dependency");
        {
            let Decoder::Matrix { result, .. } = &earlier.decoder else { unreachable!() };
            assert!(result.borrow().accepted);
            decoder.commit_source_matrix(&records, result, &candidate.corners,
                image.width as i64, image.height as i64, 32);
        }
        assert!(expired.revalidate_decode(&records, &mut decoder, view(&image), perf_counter() - 1., 1, false));
        let Decoder::Matrix { result, known, .. } = &expired.decoder else { unreachable!() };
        assert!(!result.borrow().complete && !result.borrow().accepted);
        assert_eq!(result.borrow().stop_code, 1);
        assert_eq!(known.count, 0, "final drain copied dependencies for an unadmitted new reader");
        let admission = later.decode_admissions[0];
        assert!(!later.revalidate_decode(&records, &mut decoder, view(&image), deadline, 1, true));
        assert_eq!(later.work, Work::Idle);
        assert_eq!(later.decode_admissions[0], admission);
        assert!(admission.is_finite() && admission < deadline);
        later.decode(view(&image), deadline, requested);
        assert!(later.revalidate_decode(&records, &mut decoder, view(&image), deadline, 1, true));
        let Decoder::Matrix { result, known, .. } = &later.decoder else { unreachable!() };
        assert!(result.borrow().complete && result.borrow().accepted);
        assert_eq!(known.count, 1);
        // A changed warp with unchanged count/geometry/version is still a real
        // dependency change, rather than a count-only cache-generation check.
        decoder.slots.get(&records, 0).borrow_mut().qr_warp[0] += 0.001;
        assert!(!later.revalidate_decode(&records, &mut decoder, view(&image), deadline, 1, true));
        assert_eq!(later.decode_admissions[0], admission);
        later.decode(view(&image), deadline, requested);
        let Decoder::Matrix { result, .. } = &later.decoder else { unreachable!() };
        assert!(result.borrow().accepted);
        decoder.commit_source_matrix(&records, result, &later.candidates[0].corners,
            image.width as i64, image.height as i64, 32);
        assert_eq!(decoder.count, 2, "known first body suppressed an independent identical payload");
    });
}

/// Final drain after expiry closes open watermarks yet retains an independent
/// already-decoded direct grid; no newly admitted image work is needed to commit.
#[test]
fn expired_final_drain_keeps_independent_finished_grid_behind_open_watermark() {
    let owner = ExecutionOwner::new(1);
    let mut image = Raster::new(1000, 480);
    image.qr(160, 160);
    image.qr(640, 160);
    let requested = SymbologySet::EMPTY.with(Symbology::QrCode).with(Symbology::DataMatrix);
    let mut records = RecordPool::new();
    let mut decoder = RegionDecoderKernel::new(&mut records);
    decoder.set_symbologies(requested.into());
    let mut sources = SourceActors::new();
    sources.attach(owner.frame_client());
    owner.with_frame(view(&image), f64::INFINITY, requested, FrameMode::Scan, || {
        let candidates = qr_source_candidates(&owner, &image, requested, 2);
        sources.begin(FrameMode::Scan, requested.into());
        sources.actors[0].as_ref().unwrap().lock().unwrap().work = Work::Source;
        {
            let mut later = sources.actors[1].as_ref().unwrap().lock().unwrap();
            later.candidates[0] = candidates.candidates[1];
            later.count = 1;
            later.prepare_decode(&records, &mut decoder, view(&image), f64::INFINITY, 1);
            later.decode(view(&image), f64::INFINITY, requested);
            later.work = Work::DecodeFinished;
            assert!(!later.decode_used_known, "direct grid unexpectedly consumed generic finder state");
        }
        let mut earlier = Actor::new(1);
        earlier.candidates[0] = candidates.candidates[0];
        earlier.count = 1;
        earlier.decode(view(&image), f64::INFINITY, requested);
        let Decoder::Matrix { result, .. } = &earlier.decoder else { unreachable!() };
        assert!(result.borrow().accepted);
        decoder.commit_source_matrix(&records, result, &earlier.candidates[0].corners,
            image.width as i64, image.height as i64, 32);
        sources.drain_completed(&records, &mut decoder, view(&image), 32, perf_counter() - 1.);
        assert_eq!(decoder.count, 2, "expired admission discarded an independent finished owned result");
        assert_eq!(decoder.slots.get(&records, 0).borrow().text, "000123456789");
        sources.retire();
    });
}

/// A finished source candidate dispatches/commits ready decode before the next
/// learned wave, while speculative source localization still respects owner work.
#[test]
fn finished_source_dispatches_ready_decode_before_pending_learned_proposals() {
    use super::super::LocalizationCoordinator;
    let owner = ExecutionOwner::new(1);
    let mut image = Raster::new(640, 480);
    image.qr(160, 160);
    let requested = SymbologySet::EMPTY.with(Symbology::QrCode).with(Symbology::Code39);
    let mut records = RecordPool::new();
    let mut decoder = RegionDecoderKernel::new(&mut records);
    decoder.set_symbologies(requested.into());
    let mut search = LocalizationCoordinator::new(&mut records);
    search.attach_sources(owner.frame_client());
    search.set_symbologies(requested.into());
    search.start(f64::INFINITY, 32);
    owner.with_frame(view(&image), f64::INFINITY, requested, FrameMode::Scan, || {
        let candidate = first_qr_source(&owner, &image, requested);
        search.begin_sources(FrameMode::Scan);
        {
            let mut source = search.sources.actors[1].as_ref().unwrap().lock().unwrap();
            source.candidates[0] = candidate;
            source.count = 1;
            source.work = Work::SourceFinished;
        }
        assert!(!search.linear_done);
        assert!(search.poll_ready_sources(&records, &mut decoder, view(&image)));
        search.commit_source_ready(&records, &mut decoder, view(&image), 32);
        assert_eq!(decoder.count, 1, "a finished source waited behind a new linear decode wave");
        assert_eq!(decoder.slots.get(&records, 0).borrow().text, "000123456789");
        assert!(!search.linear_done);
        search.sources.retire();
    });
}

/// A provisional skip had no job share: if a real canonical replacement makes it
/// eligible, first admission uses the current remaining original deadline once,
/// rather than inheriting an expired/nonexistent share or resetting the clock.
#[test]
fn newly_eligible_frontier_candidate_gets_its_first_remaining_deadline_share() {
    let owner = ExecutionOwner::new(1);
    let mut image = Raster::new(1000, 480);
    image.qr(160, 160);
    image.qr(640, 160);
    let requested = SymbologySet::EMPTY.with(Symbology::QrCode);
    let mut records = RecordPool::new();
    let mut decoder = RegionDecoderKernel::new(&mut records);
    decoder.set_symbologies(requested.into());
    let candidates = owner.with_frame(view(&image), f64::INFINITY, requested, FrameMode::Scan,
        || qr_source_candidates(&owner, &image, requested, 2));
    let deadline = perf_counter() + 120.;
    owner.with_frame(view(&image), deadline, requested, FrameMode::Scan, || {
        let mut earlier = Actor::new(1);
        earlier.candidates[0] = candidates.candidates[0];
        earlier.count = 1;
        earlier.decode(view(&image), deadline, requested);
        let Decoder::Matrix { result, .. } = &earlier.decoder else { unreachable!() };
        assert!(result.borrow().accepted);
        decoder.commit_source_matrix(&records, result, &earlier.candidates[0].corners,
            image.width as i64, image.height as i64, 32);
        let mut later = Actor::new(1);
        later.candidates[0] = candidates.candidates[0];
        later.count = 1;
        later.prepare_decode(&records, &mut decoder, view(&image), deadline, 2);
        assert!(!later.decode_eligible[0] && !later.decode_admitted[0]);

        // A canonical replacement can evict a formerly covering result. Model
        // that owner-state transition with a second genuinely decoded record;
        // no payload/decoder result or admission timestamp is manufactured.
        earlier.candidates[0] = candidates.candidates[1];
        earlier.decode(view(&image), deadline, requested);
        let Decoder::Matrix { result, .. } = &earlier.decoder else { unreachable!() };
        assert!(result.borrow().accepted);
        decoder.commit_source_matrix(&records, result, &earlier.candidates[0].corners,
            image.width as i64, image.height as i64, 32);
        assert_eq!(decoder.count, 2);
        barry_core__pd_copy(decoder.slots.get(&records, 0), decoder.slots.get(&records, 1));
        decoder.count = 1;

        let before = perf_counter();
        assert!(!later.revalidate_decode(&records, &mut decoder, view(&image), deadline, 2, true));
        let after = perf_counter();
        let admission = later.decode_admissions[0];
        assert!(later.decode_admitted[0] && later.decode_eligible[0]);
        assert!(admission >= before + (deadline - before) / 3.
            && admission <= after + (deadline - after) / 3.,
            "first admission did not use the current remaining original deadline");
        later.decode(view(&image), deadline, requested);
        let Decoder::Matrix { result, .. } = &later.decoder else { unreachable!() };
        assert!(result.borrow().complete && result.borrow().accepted);
        decoder.commit_source_matrix(&records, result, &later.candidates[0].corners,
            image.width as i64, image.height as i64, 32);
        assert_eq!(decoder.count, 2, "a provisional skip suppressed an independently eligible body");
        assert_eq!(later.decode_admissions[0], admission);
    });
}

/// Rasterize the checked-in writer grid without calling the recognizer.
fn paint_aztec(image: &mut Raster, name: &str, left: usize, top: usize) -> crate::Region {
    let grid = crate::aztec::tests::Grid::named(name);
    let side = grid.side;
    let pitch = 8;
    for (index, cell) in grid.cells.into_iter().enumerate() {
        if cell == 0 { continue; }
        let x = left + index % side * pitch;
        let y = top + index / side * pitch;
        image.fill(x, y, x + pitch, y + pitch, 0);
    }
    crate::pdf417::test_images::rectangle(left, top, left + side * pitch, top + side * pitch)
}

#[test]
fn aztec_workspace_discovers_decodes_and_reuses_attached_and_unbound_paths() {
    use crate::pdf417::test_images::body_iou;
    let owner = ExecutionOwner::new(1);
    let requested = SymbologySet::EMPTY.with(Symbology::Aztec);
    let mut image = Raster::new(340, 184);
    let binary = paint_aztec(&mut image, "compact-binary", 23, 29);
    let text = paint_aztec(&mut image, "full-1", 177, 18);
    let frame = view(&image);
    let mut negative = Raster::new(180, 180);
    let damaged = paint_aztec(&mut negative, "beyond-radius", 25, 30);
    let bad = view(&negative);
    let deadline = f64::INFINITY;
    for attached in [false, true] {
        let mut records = RecordPool::new();
        let mut workspace = PortableWorkspace::new(&mut records);
        let mut supplied = BarryRegionInputs::new(&mut records);
        if attached { workspace.attach_sources(owner.frame_client()); }
        workspace.set_symbologies(requested.into());

        let locate = |workspace: &mut PortableWorkspace, image: MatrixImage<'_>, cap| {
            owner.with_frame(image, deadline, requested, FrameMode::Localize, || {
                workspace.find_regions(&records, image.pixels, image.width, image.height,
                    image.stride, deadline, cap)
            })
        };
        assert_eq!(locate(&mut workspace, frame, 2), 2);
        assert_eq!(workspace.stop_code, 0);
        assert_eq!(locate(&mut workspace, frame, 1), 1);
        assert_eq!(workspace.stop_code, 2);
        assert_eq!(locate(&mut workspace, bad, 1), 1);
        assert_eq!(workspace.stop_code, 0);
        let region = workspace.localizer.slots.get(&records, 0).borrow();
        assert_eq!(region.matrix_origin, AZTEC_ORIGIN);
        assert!(body_iou(&std::array::from_fn(|i| region.corners[i]), &damaged) >= 0.8);
        drop(region);

        for (image, limit, expected, stop) in [(bad, 1, 0, 0), (frame, 1, 1, 2), (frame, 2, 2, 0)] {
            owner.with_frame(image, deadline, requested, FrameMode::Scan, || {
                assert_eq!(workspace.scan(&records, image.pixels, image.width, image.height,
                    image.stride, deadline, limit), expected);
            });
            assert_eq!(workspace.stop_code, stop);
        }
        let check_payloads = |workspace: &PortableWorkspace| {
            for (index, body, bytes, compact) in [
                (0, &text, &b"BARRY42"[..], false), (1, &binary, &b"\0\xffA\0"[..], true),
            ] {
                let result = workspace.decoder.slots.get(&records, index).borrow();
                let info = result.aztec.as_deref().unwrap();
                assert_eq!((result.symbology.as_str(), result.votes, result.scanlines), ("AZTEC", 1, 0));
                assert_eq!(info.payload_bytes(), bytes);
                assert_eq!(info.mode.unwrap().compact, compact);
                assert_eq!(info.has_text, !compact);
                assert_eq!(result.text, if compact { "" } else { "BARRY42" });
                assert!(body_iou(&std::array::from_fn(|i| result.corners[i]), body) >= 0.8);
            }
            assert_eq!(workspace.decoder.source_read_count, 0, "Aztec touched another family's memo");
        };
        check_payloads(&workspace);

        for (image, bodies, expected) in [(bad, &[&damaged][..], 0), (frame, &[&binary, &text][..], 2)] {
            for (i, body) in bodies.iter().enumerate() {
                supplied.set(&records, i, &body.corners);
            }
            owner.with_frame(image, deadline, requested, FrameMode::DecodeRegions, || {
                assert_eq!(workspace.decode_regions(&records, image.pixels, image.width,
                    image.height, image.stride, supplied.slots, bodies.len() as i64, deadline), expected);
            });
            assert_eq!(workspace.localization_ms, 0.);
            assert_eq!(workspace.stop_code, 0);
        }
        check_payloads(&workspace);
        let expired = perf_counter() - 1.;
        owner.with_frame(frame, expired, requested, FrameMode::Scan, || {
            assert_eq!(workspace.scan(&records, frame.pixels, frame.width, frame.height,
                frame.stride, expired, 2), 0);
        });
        assert_eq!(workspace.stop_code, 1);
        assert_eq!(locate(&mut workspace, frame, 2), 2);
        assert_eq!(workspace.stop_code, 0);
    }
}

#[test]
fn attached_qr_and_aztec_outputs_both_retire_in_a_mixed_frame() {
    let owner = ExecutionOwner::new(1);
    let requested = SymbologySet::EMPTY.with(Symbology::QrCode).with(Symbology::Aztec);
    let mut image = Raster::new(650, 420);
    image.qr(200, 112);
    paint_aztec(&mut image, "compact-text", 395, 208);
    let frame = view(&image);
    let mut records = RecordPool::new();
    let mut workspace = PortableWorkspace::new(&mut records);
    workspace.attach_sources(owner.frame_client());
    workspace.set_symbologies(requested.into());
    owner.with_frame(frame, f64::INFINITY, requested, FrameMode::Scan, || {
        assert_eq!(workspace.scan(&records, frame.pixels, frame.width, frame.height,
            frame.stride, f64::INFINITY, 32), 2);
    });
    assert_eq!(workspace.stop_code, 0);
    let qr = workspace.decoder.slots.get(&records, 0).borrow();
    let aztec = workspace.decoder.slots.get(&records, 1).borrow();
    assert_eq!(qr.symbology, "QR_CODE");
    assert_eq!(qr.text, "000123456789");
    assert!(qr.aztec.as_deref().unwrap().mode.is_none());
    assert_eq!(aztec.symbology, "AZTEC");
    assert_eq!(aztec.aztec.as_deref().unwrap().payload_bytes(), b"BARRY42");
    assert_eq!(aztec.qr_version, 0);
}
