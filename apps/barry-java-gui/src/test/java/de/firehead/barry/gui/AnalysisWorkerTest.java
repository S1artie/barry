// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.gui;

import de.firehead.barry.input.SymbologySelection;
import de.firehead.barry.input.symbologies.DataBarOptions;
import de.firehead.barry.input.symbologies.EanUpcOptions;
import de.firehead.barry.input.symbologies.EanUpcOptions.SupplementPolicy;
import de.firehead.barry.input.symbologies.ItfOptions;
import de.firehead.barry.input.symbologies.MaxiCodeOptions;
import de.firehead.barry.input.symbologies.Pdf417Options;
import de.firehead.barry.input.symbologies.QrOptions;
import de.firehead.barry.input.symbologies.SubtypeSelection;
import de.firehead.barry.input.symbologies.SymbologyOptions;
import de.firehead.barry.output.DecodingResult;
import de.firehead.barry.output.ExecutionInfo;
import de.firehead.barry.output.LocalizationResult;
import de.firehead.barry.output.LocalizationStop;
import de.firehead.barry.symbologies.DataBarSubtype;
import de.firehead.barry.symbologies.EanUpcSubtype;
import de.firehead.barry.symbologies.ItfSubtype;
import de.firehead.barry.symbologies.Pdf417Subtype;
import de.firehead.barry.symbologies.QrSubtype;
import de.firehead.barry.symbologies.Symbology;
import java.awt.image.BufferedImage;
import java.util.ArrayList;
import java.util.Collections;
import java.util.EnumSet;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.OptionalInt;
import java.util.OptionalLong;
import java.util.Set;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.Function;
import java.util.stream.Collectors;
import org.junit.Test;
import static org.junit.Assert.*;

/** Scheduling-only controls. Actual JNI results are covered by the installed consumer selftests. */
public final class AnalysisWorkerTest {
    private static final Optional<SymbologySelection> MAXICODE = Optional.of(
            SymbologySelection.builder().symbologies(MaxiCodeOptions.defaults()).build());

    private static ExecutionInfo execution() {
        return ExecutionInfo.builder(1, 1).poolHelpers(0).participantsUsed(1).peakParticipants(1).build();
    }

    private static final class Harness implements AnalysisWorker.Listener, AnalysisWorker.Owner {
        final BlockingQueue<Runnable> delivery = new LinkedBlockingQueue<>();
        final CountDownLatch entered = new CountDownLatch(1);
        final CountDownLatch release = new CountDownLatch(1);
        final CountDownLatch drained = new CountDownLatch(1);
        final List<String> calls = Collections.synchronizedList(new ArrayList<>());
        final List<AnalysisWorker.Request> accepted = new ArrayList<>();
        final List<Throwable> failures = new ArrayList<>();
        final AtomicInteger opened = new AtomicInteger();
        final AtomicInteger closed = new AtomicInteger();
        final AnalysisWorker worker;
        final Optional<RuntimeException> firstCallFailure;
        volatile boolean inCall;
        volatile boolean releasedActive;

        Harness() { this(Optional.empty()); }

        Harness(final Optional<RuntimeException> openFailure) {
            this(openFailure, Optional.empty());
        }

        Harness(final Optional<RuntimeException> openFailure, final Optional<RuntimeException> firstCallFailure) {
            this.firstCallFailure = firstCallFailure;
            worker = new AnalysisWorker(delivery::add, this, () -> {
                opened.incrementAndGet();
                if (openFailure.isPresent()) throw openFailure.get();
                return this;
            });
        }
        /**
         * Records scheduling dispatch and blocks only the first call for interleaving controls.
         *
         * @param operation explicit decoding or geometry-only operation
         * @param frame normalized grayscale input
         */
        private void call(final String operation, final ImageNormalizer.Frame frame) {
            calls.add(operation + ":" + frame.source);
            if (calls.size() == 1) {
                inCall = true; entered.countDown();
                try { if (!release.await(10, TimeUnit.SECONDS)) throw new IllegalStateException("test did not release owner"); }
                catch (final InterruptedException failure) { throw new IllegalStateException(failure); }
                finally { inCall = false; }
                if (firstCallFailure.isPresent()) throw firstCallFailure.get();
            }
        }
        /** {@inheritDoc} */
        public DecodingResult detect(final ImageNormalizer.Frame frame, final OptionalLong budget,
                final int cap, final Optional<SymbologySelection> selection) {
            call("detect:" + familyName(selection), frame);
            return DecodingResult.builder(true, LocalizationStop.COMPLETE, execution()).build();
        }
        /** {@inheritDoc} */
        public LocalizationResult localize(final ImageNormalizer.Frame frame,
                final OptionalLong budget, final int cap,
                final Optional<SymbologySelection> selection) {
            call("localize:" + familyName(selection), frame);
            return LocalizationResult.builder(true, LocalizationStop.COMPLETE, execution()).build();
        }

        private static String familyName(final Optional<SymbologySelection> selection) {
            return selection.map((final SymbologySelection value) ->
                    value.getSymbologies().stream().map(option -> option.getSymbology().name())
                            .sorted().collect(Collectors.joining(","))).orElse("all");
        }
        /** {@inheritDoc} */
        public void close() { releasedActive = inCall; closed.incrementAndGet(); drained.countDown(); }
        /** {@inheritDoc} */
        public void completed(final AnalysisWorker.Request request, final AnalysisWorker.Outcome outcome) { accepted.add(request); }
        /** {@inheritDoc} */
        public void failed(final AnalysisWorker.Request request, final Throwable failure) { failures.add(failure); }
        /** {@inheritDoc} */
        public void closed(final Optional<Throwable> failure) { failure.ifPresent(failures::add); }
        /**
         * Delivers one queued callback under a bounded scheduling-test wait.
         *
         * @throws Exception if callback waiting or delivery fails
         */
        void deliverOne() throws Exception {
            final Runnable callback = delivery.poll(10, TimeUnit.SECONDS);
            assertNotNull("missing callback", callback); callback.run();
        }
        /**
         * Releases the scheduling barrier and requests bounded asynchronous drain.
         *
         * @throws Exception if waiting for owner drain is interrupted
         */
        void cleanup() throws Exception {
            release.countDown(); worker.closeAsync();
            assertTrue(drained.await(10, TimeUnit.SECONDS));
        }
    }
    /**
     * Creates an independent one-pixel normalized scheduling input.
     *
     * @param source display source identity
     * @return normalized one-pixel frame
     * @throws Exception if normalizing the test frame fails
     */
    private static ImageNormalizer.Frame frame(final String source) throws Exception {
        return ImageNormalizer.normalize(new BufferedImage(1, 1, BufferedImage.TYPE_INT_RGB), 1, source);
    }
    /**
     * Verifies lazy reuse, latest-only pending replacement and full-width budgets.
     *
     * @throws Exception if fixture preparation or bounded coordination fails
     */
    @Test public void ownerIsLazyReusedAndOnlyLatestPendingSurvives() throws Exception {
        final Harness h = new Harness();
        try {
            assertEquals(0, h.opened.get());
            h.worker.submit(frame("A"), AnalysisWorker.Operation.DETECT, OptionalLong.empty(), 32,
                MAXICODE);
            assertTrue(h.entered.await(10, TimeUnit.SECONDS));
            h.worker.submit(frame("B"), AnalysisWorker.Operation.DETECT, OptionalLong.of(20), 2,
                Optional.empty());
            h.worker.submit(frame("C"), AnalysisWorker.Operation.FIND_REGIONS,
                OptionalLong.of(Long.MAX_VALUE), 4, MAXICODE);
            h.release.countDown(); h.deliverOne(); h.deliverOne();
            assertEquals(java.util.Arrays.asList("detect:MAXICODE:A", "localize:MAXICODE:C"), h.calls);
            assertEquals(1, h.opened.get()); assertEquals(1, h.accepted.size());
            assertEquals("C", h.accepted.get(0).frame.source);
            assertEquals(OptionalLong.of(Long.MAX_VALUE), h.accepted.get(0).budget);
            assertEquals(MAXICODE, h.accepted.get(0).selection);
            assertEquals(4, h.accepted.get(0).cap);
            assertTrue(h.failures.isEmpty());
        } finally { h.cleanup(); }
        assertEquals(1, h.closed.get()); assertFalse(h.releasedActive);
    }
    /**
     * Verifies invalidation also suppresses callbacks already in the delivery queue.
     *
     * @throws Exception if fixture preparation or bounded coordination fails
     */
    @Test public void invalidateRejectsEvenAnAlreadyQueuedReply() throws Exception {
        final Harness h = new Harness();
        try {
            h.worker.submit(frame("source"), AnalysisWorker.Operation.DETECT, OptionalLong.empty(),
                32, Optional.empty());
            assertTrue(h.entered.await(10, TimeUnit.SECONDS)); h.release.countDown();
            final Runnable reply = h.delivery.poll(10, TimeUnit.SECONDS); assertNotNull(reply);
            h.worker.invalidate(); reply.run();
            assertTrue(h.accepted.isEmpty()); assertTrue(h.failures.isEmpty());
        } finally { h.cleanup(); }
    }

    /**
     * Verifies a queued selection owns both mutable source sets before the owner receives it.
     * @throws Exception if fixture preparation or bounded coordination fails
     */
    @Test public void queuedRetailSelectionRetainsItsSubmissionValues() throws Exception {
        final Harness h = new Harness();
        try {
            h.worker.submit(frame("first"), AnalysisWorker.Operation.DETECT, OptionalLong.empty(),
                    32, Optional.empty());
            assertTrue(h.entered.await(10, TimeUnit.SECONDS));
            final EnumSet<EanUpcSubtype> subtypes = EnumSet.of(EanUpcSubtype.EAN_13);
            final EanUpcOptions retail = EanUpcOptions.builder()
                    .subtypes(SubtypeSelection.<EanUpcSubtype>builder().subtypes(subtypes).build())
                    .supplement(SupplementPolicy.REQUIRE_2).build();
            final Set<SymbologyOptions> enabled = new HashSet<>(Collections.singleton(retail));
            final SymbologySelection selection = SymbologySelection.builder().symbologies(enabled).build();
            h.worker.submit(frame("queued"), AnalysisWorker.Operation.DETECT, OptionalLong.empty(),
                    32, Optional.of(selection));
            enabled.clear();
            subtypes.clear();
            h.release.countDown();
            h.deliverOne(); h.deliverOne();
            assertEquals(java.util.Arrays.asList("detect:all:first", "detect:EAN_UPC:queued"),
                    h.calls);
            assertEquals(1, h.accepted.size());
            final Set<SymbologyOptions> captured = h.accepted.get(0).selection.get().getSymbologies();
            assertEquals(1, captured.size());
            final EanUpcOptions options = (EanUpcOptions) captured.iterator().next();
            assertEquals(EnumSet.of(EanUpcSubtype.EAN_13), options.getSubtypes().get().getSubtypes());
            assertEquals(SupplementPolicy.REQUIRE_2, options.getSupplement());
            assertTrue(h.failures.isEmpty());
        } finally { h.cleanup(); }
    }

    /**
     * Keeps blank and zero different, rejects invalid intermediate text and owns a queued range.
     * @throws Exception if fixture preparation or bounded coordination fails
     */
    @Test public void itfFieldsValidateAndQueuedSelectionOwnsBounds() throws Exception {
        assertEquals(OptionalInt.empty(), BarryGui.digitBound(""));
        assertEquals(OptionalInt.of(0), BarryGui.digitBound("0"));
        assertEquals(OptionalInt.of(Integer.MAX_VALUE), BarryGui.digitBound("2147483647"));
        for (final String invalid : new String[] {"-", "1.5", "+1", " 1", "\u0661", "2147483648"})
            assertThrows(IllegalArgumentException.class, () -> BarryGui.digitBound(invalid));
        final EnumSet<ItfSubtype> subtypes = EnumSet.of(ItfSubtype.IATA_2_OF_5);
        assertThrows(IllegalArgumentException.class, () -> BarryGui.validateDigitBounds(
                BarryGui.digitBound("5"), BarryGui.digitBound("4")));
        assertThrows(IllegalArgumentException.class, () ->
                ItfOptions.builder().minLength(5).maxLength(4).build());
        final Harness h = new Harness();
        try {
            h.worker.submit(frame("first"), AnalysisWorker.Operation.DETECT, OptionalLong.empty(),
                    32, Optional.empty());
            assertTrue(h.entered.await(10, TimeUnit.SECONDS));
            final ItfOptions itf = ItfOptions.builder()
                    .subtypes(SubtypeSelection.<ItfSubtype>builder().subtypes(subtypes).build())
                    .minLength(BarryGui.digitBound("5")).maxLength(BarryGui.digitBound("5")).build();
            final SymbologySelection selection = SymbologySelection.builder().symbologies(itf).build();
            h.worker.submit(frame("queued"), AnalysisWorker.Operation.DETECT, OptionalLong.empty(),
                    32, Optional.of(selection));
            subtypes.clear();
            h.release.countDown();
            h.deliverOne(); h.deliverOne();
            assertEquals(java.util.Arrays.asList("detect:all:first", "detect:ITF:queued"), h.calls);
            assertEquals(1, h.accepted.size());
            final Set<SymbologyOptions> options = h.accepted.get(0).selection.get().getSymbologies();
            assertEquals(1, options.size());
            final ItfOptions captured = (ItfOptions) options.iterator().next();
            assertEquals(EnumSet.of(ItfSubtype.IATA_2_OF_5), captured.getSubtypes().get().getSubtypes());
            assertEquals(OptionalInt.of(5), captured.getMinLength());
            assertEquals(OptionalInt.of(5), captured.getMaxLength());
            assertTrue(h.failures.isEmpty());
        } finally { h.cleanup(); }
    }

    /**
     * A queued operation owns each enabled family's subtype set; disabled options are absent.
     * @throws Exception if fixture preparation or bounded coordination fails
     */
    @Test public void queuedFamilySelectionRetainsAllChildChoices() throws Exception {
        final Harness h = new Harness();
        try {
            h.worker.submit(frame("first"), AnalysisWorker.Operation.DETECT, OptionalLong.empty(),
                    32, Optional.empty());
            assertTrue(h.entered.await(10, TimeUnit.SECONDS));
            final EnumSet<QrSubtype> qr = EnumSet.of(QrSubtype.MICRO_QR);
            final EnumSet<Pdf417Subtype> pdf417 = EnumSet.of(Pdf417Subtype.STANDARD);
            final EnumSet<DataBarSubtype> dataBar = EnumSet.of(DataBarSubtype.TRUNCATED);
            final QrOptions qrOptions = QrOptions.builder()
                    .subtypes(SubtypeSelection.<QrSubtype>builder().subtypes(qr).build()).build();
            final Pdf417Options pdf417Options = Pdf417Options.builder()
                    .subtypes(SubtypeSelection.<Pdf417Subtype>builder().subtypes(pdf417).build()).build();
            final DataBarOptions dataBarOptions = DataBarOptions.builder()
                    .subtypes(SubtypeSelection.<DataBarSubtype>builder().subtypes(dataBar).build()).build();
            final SymbologySelection single = SymbologySelection.builder().symbologies(qrOptions).build();
            final SymbologySelection multiple = SymbologySelection.builder()
                    .symbologies(qrOptions, pdf417Options, dataBarOptions).build();
            h.worker.submit(frame("queued"), AnalysisWorker.Operation.FIND_REGIONS,
                    OptionalLong.empty(), 32, Optional.of(single));
            qr.clear();
            pdf417.clear();
            dataBar.clear();
            h.release.countDown();
            h.deliverOne(); h.deliverOne();
            assertEquals(java.util.Arrays.asList("detect:all:first", "localize:QR_CODE:queued"), h.calls);
            assertEquals(1, h.accepted.size());
            final Set<SymbologyOptions> capturedSingle = h.accepted.get(0).selection.get().getSymbologies();
            assertEquals(1, capturedSingle.size());
            final QrOptions capturedQr = (QrOptions) capturedSingle.iterator().next();
            assertEquals(EnumSet.of(QrSubtype.MICRO_QR), capturedQr.getSubtypes().get().getSubtypes());

            h.worker.submit(frame("multiple"), AnalysisWorker.Operation.FIND_REGIONS,
                    OptionalLong.empty(), 32, Optional.of(multiple));
            h.deliverOne();
            assertEquals(java.util.Arrays.asList("detect:all:first", "localize:QR_CODE:queued",
                    "localize:GS1_DATABAR,PDF417,QR_CODE:multiple"), h.calls);
            assertEquals(2, h.accepted.size());
            final Map<Symbology, SymbologyOptions> captured = h.accepted.get(1).selection.get()
                    .getSymbologies().stream()
                    .collect(Collectors.toMap(SymbologyOptions::getSymbology, Function.identity()));
            assertEquals(EnumSet.of(Symbology.QR_CODE, Symbology.PDF417, Symbology.GS1_DATABAR), captured.keySet());
            assertEquals(EnumSet.of(QrSubtype.MICRO_QR),
                    ((QrOptions) captured.get(Symbology.QR_CODE)).getSubtypes().get().getSubtypes());
            assertEquals(EnumSet.of(Pdf417Subtype.STANDARD),
                    ((Pdf417Options) captured.get(Symbology.PDF417)).getSubtypes().get().getSubtypes());
            assertEquals(EnumSet.of(DataBarSubtype.TRUNCATED),
                    ((DataBarOptions) captured.get(Symbology.GS1_DATABAR)).getSubtypes().get().getSubtypes());
            assertTrue(h.failures.isEmpty());
        } finally { h.cleanup(); }
    }

    /**
     * Verifies idempotent asynchronous close drains before release and drops replies.
     *
     * @throws Exception if fixture preparation or bounded coordination fails
     */
    @Test public void closeDrainsActiveCallAndRejectsActiveAndPending() throws Exception {
        final Harness h = new Harness();
        try {
            h.worker.submit(frame("active"), AnalysisWorker.Operation.DETECT, OptionalLong.empty(),
                32, MAXICODE);
            assertTrue(h.entered.await(10, TimeUnit.SECONDS));
            h.worker.submit(frame("pending"), AnalysisWorker.Operation.FIND_REGIONS,
                OptionalLong.empty(), 32, Optional.empty());
            h.worker.closeAsync(); h.worker.closeAsync();
            assertEquals(0, h.closed.get());
            h.release.countDown(); assertTrue(h.drained.await(10, TimeUnit.SECONDS));
            h.deliverOne(); h.deliverOne();
            assertTrue(h.accepted.isEmpty()); assertTrue(h.failures.isEmpty());
            assertEquals(Collections.singletonList("detect:MAXICODE:active"), h.calls);
            assertEquals(1, h.closed.get()); assertFalse(h.releasedActive);
        } finally { h.cleanup(); }
    }

    /** Caches the original owner initialization failure and still signals terminal closure. */
    @Test public void failedInitializationIsNotRetriedAndCloseHasNoReleaseFailure() throws Exception {
        final IllegalStateException original = new IllegalStateException("test owner creation failed");
        final Harness h = new Harness(Optional.of(original));
        try {
            h.worker.submit(frame("first"), AnalysisWorker.Operation.DETECT, OptionalLong.empty(),
                32, Optional.empty());
            h.deliverOne();
            assertSame(original, h.failures.get(0));
            h.worker.submit(frame("second"), AnalysisWorker.Operation.DETECT, OptionalLong.empty(),
                32, Optional.empty());
            h.deliverOne();
            assertSame(original, h.failures.get(1));
            assertEquals(1, h.opened.get());
            assertTrue(h.accepted.isEmpty());
        } finally { h.worker.closeAsync(); }
        h.deliverOne();
        assertEquals(2, h.failures.size());
        assertEquals(0, h.closed.get());
    }

    /** A new submission can reuse the same owner only after a request rejection. */
    @Test public void requestRejectionAndFatalFailureHaveDifferentRecovery() throws Exception {
        for (final RuntimeException problem : new RuntimeException[] {
                new IllegalArgumentException("bad frame"), new IllegalStateException("failed owner")}) {
            final Harness h = new Harness(Optional.empty(), Optional.of(problem));
            try {
                h.release.countDown();
                h.worker.submit(frame("first"), AnalysisWorker.Operation.DETECT, OptionalLong.empty(), 32, MAXICODE);
                h.deliverOne();
                assertSame(problem, h.failures.get(0));
                h.worker.submit(frame("next"), AnalysisWorker.Operation.DETECT, OptionalLong.empty(), 32, MAXICODE);
                h.deliverOne();
                if (problem instanceof IllegalArgumentException) {
                    assertEquals(2, h.calls.size());
                    assertEquals("next", h.accepted.get(0).frame.source);
                    assertEquals(0, h.closed.get());
                } else {
                    assertEquals(1, h.calls.size());
                    assertTrue(h.accepted.isEmpty());
                    assertSame(problem, h.failures.get(1));
                    assertEquals(1, h.closed.get());
                }
                assertEquals(1, h.opened.get());
            } finally { h.cleanup(); }
            h.deliverOne();
            assertEquals(1, h.closed.get());
        }
    }
}
