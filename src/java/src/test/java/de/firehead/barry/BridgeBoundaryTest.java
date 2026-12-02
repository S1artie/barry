// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry;

import de.firehead.barry.internal.NativeBridge;
import de.firehead.barry.internal.NativeResultAssembly;
import de.firehead.barry.internal.SelectionWords;
import de.firehead.barry.input.*;
import de.firehead.barry.input.symbologies.DataMatrixOptions;
import de.firehead.barry.input.symbologies.SymbologyOptions;
import de.firehead.barry.output.*;
import java.nio.ByteBuffer;
import java.util.Optional;
import java.util.OptionalLong;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.Test;
import static org.junit.Assert.*;

/** Calls the real JNI entrypoints to exercise errors below Java facade validation. */
public class BridgeBoundaryTest {
    static class Sink implements NativeBridge.ResultSink {
        final AtomicInteger finishes = new AtomicInteger();
        /**
         * Ignores decoded records in this transport-control sink; these tests inspect error and
         * finalization behavior rather than recognition contents.
         */
        public void barcode(final String text, final String symbology, final int left, final int top, final int right, final int bottom,
                final double[] corners, final int votes, final int scanlines, final double fitError,
                final int[] qr, final int[] dm, final byte[] payload, final int[] pdf,
                final String macroFileId, final int[] aztec, final byte[] sequenceId,
                final int[] maxicode, final String postalCode, final String countryCode,
                final String serviceClass, final int[] dataBar, final byte[] dataBarBytes,
                final int[] dotcode, final int[] hanXin, final int eanUpcSubtype,
                final int eanUpcSupplementLength,
                final int itfSubtype) { }
        /**
         * Ignores localization records in this transport-control sink; transport-boundary tests use
         * supplied-region operations.
         */
        public void region(final int left, final int top, final int right, final int bottom, final double[] corners) { }
        /**
         * Counts successful finalization callbacks atomically so tests can distinguish complete
         * requests from validation rejection.
         */
        public void finish(final boolean complete, final int stop, final double localizationMs,
                final int available, final int limit, final int helpers, final int used, final int peak) { finishes.incrementAndGet(); }
    }
    static void decode(final long handle, final Object pixels, final boolean direct, final int offset, final int length,
            final long entry, final NativeBridge.ResultSink sink) {
        NativeBridge.process(handle, pixels, direct, offset, length, 5, 2, 6,
                2, 0, 0xfee70, 0xf, 0, 7, 0, -1, 7, 3, 127, 1,
                128, new double[0], 0, entry, sink);
    }

    /**
     * Exercises real JNI offset/length validation for arrays and direct buffers, confirms recovery
     * after bad arguments, and rejects a stale handle after repeated native close.
     */
    @Test public void invalidNativeWindowsDoNotPoisonAndStaleHandlesNeverDereferencePointers() {
        NativeLibrary.load();
        assertEquals(16, NativeBridge.abiVersion());
        assertEquals(12, NativeBridge.bridgeVersion());
        assertEquals(6, NativeBridge.optionsContractVersion());
        assertEquals(0xfee70, NativeBridge.supportedSymbologyMask());
        final long handle = NativeBridge.create(false, 0);
        try {
            final long owner = handle;
            ImageBoundaryTest.invalid(() -> decode(owner, ByteBuffer.allocateDirect(11), true,
                    Integer.MAX_VALUE, 11, System.nanoTime(), new Sink()), "image buffer too small");
            ImageBoundaryTest.invalid(() -> decode(owner, new byte[11], false,
                    -1, 11, System.nanoTime(), new Sink()), "image buffer too small");
            ImageBoundaryTest.invalid(() -> decode(owner, new byte[11], false,
                    1, 11, System.nanoTime(), new Sink()), "image buffer too small");
            ImageBoundaryTest.invalid(() -> decode(owner, ByteBuffer.wrap(new byte[11]), true,
                    0, 11, System.nanoTime(), new Sink()), "a direct ByteBuffer is required");
            final Sink sink = new Sink();
            decode(owner, new byte[11], false, 0, 11, System.nanoTime(), sink);
            assertEquals(1, sink.finishes.get());
        } finally { NativeBridge.close(handle); NativeBridge.close(handle); }
        try { decode(handle, new byte[11], false, 0, 11, System.nanoTime(), new Sink()); fail("stale handle accepted"); }
        catch (final IllegalStateException expected) { assertEquals("native owner is closed", expected.getMessage()); }
    }

    /**
     * Throws a sentinel exception from result finalization to verify identity-preserving
     * propagation, unchanged borrowed pixels, poisoned-owner rejection and continued operation of
     * an independent owner.
     */
    @Test public void pendingJavaConversionExceptionPoisonsOnlyItsOwnerAndPreservesException() {
        NativeLibrary.load();
        final long failed = NativeBridge.create(false, 0), healthy = NativeBridge.create(false, 0);
        final IllegalStateException sentinel = new IllegalStateException("intentional result conversion failure");
        try {
            final Sink throwing = new Sink() {
                /**
                 * Intentionally throws the captured sentinel during JNI finalization to test
                 * exception identity and owner-local poisoning.
                 */
                @Override public void finish(final boolean complete, final int stop, final double localizationMs,
                        final int available, final int limit, final int helpers, final int used, final int peak) { throw sentinel; }
            };
            final byte[] input = new byte[11], before = input.clone();
            try { decode(failed, input, false, 0, 11, System.nanoTime(), throwing); fail("conversion failure swallowed"); }
            catch (final IllegalStateException expected) { assertSame(sentinel, expected); }
            assertArrayEquals(before, input);
            try { decode(failed, input, false, 0, 11, System.nanoTime(), new Sink()); fail("poisoned owner accepted call"); }
            catch (final IllegalStateException expected) { assertEquals("native owner is poisoned", expected.getMessage()); }
            final Sink sink = new Sink();
            decode(healthy, input, false, 0, 11, System.nanoTime(), sink);
            assertEquals(1, sink.finishes.get());
        } finally { NativeBridge.close(failed); NativeBridge.close(healthy); }
    }

    /**
     * Supplies an entry timestamp 50 milliseconds in the past with a 10-millisecond budget;
     * requires an empty deadline result and zero supplied-region localization time rather than
     * restarting the clock in JNI.
     */
    @Test public void alreadyConsumedOriginalEntryIsNotRestartedByJNI() {
        NativeLibrary.load();
        final long handle = NativeBridge.create(false, 0);
        try {
            final SelectionWords words = FacadeSupport.selection(Optional.empty());
            assertEquals(1, words.dataBarReadLinkedComponent);
            final NativeResultAssembly sink = NativeResultAssembly.create(words);
            final long entry = System.nanoTime() - 50_000_000L;
            NativeBridge.process(handle, new byte[11], false, 0, 11, 5, 2, 6,
                    2, 10, words.enabledMask, words.eanUpcSubtypes, words.supplementPolicy,
                    words.itfSubtypes, words.itfMinLength, words.itfMaxLength, words.qrSubtypes,
                    words.pdf417Subtypes, words.dataBarSubtypes, words.dataBarReadLinkedComponent,
                    128, new double[0], 0, entry, sink);
            final DecodingResult result = sink.decoding(entry, OptionalLong.of(10));
            assertEquals(Optional.of(LocalizationStop.DEADLINE), result.getStopReason());
            assertFalse(result.isComplete()); assertTrue(result.getBarcodes().isEmpty());
            assertTrue(result.getElapsedMs() >= 50); assertEquals(0.0, result.getLocalizationMs(), 0.0);
        } finally { NativeBridge.close(handle); }
    }

    /**
     * Unknown mixed capability bits reject before finalization; valid reuse retains the explicit
     * allocation.
     */
    @Test public void invalidSelectionWordsAreWholeCallErrorsAndOwnerRemainsReusable() {
        NativeLibrary.load();
        final long handle = NativeBridge.create(false, 1);
        try {
            for (final int[] selection : new int[][] {
                    {1, 0xf, 0, 7, 0, -1, 7, 3, 127},
                    {0x3fff0, 0xf, 0, 7, 0, -1, 7, 3, 127},
                    {0x80, 0xf, 0, 7, 0, -1, 7, 3, 127},
                    {0x100, 0xf, 0, 7, 0, -1, 7, 3, 127},
                    {0x1000, 0xf, 0, 7, 0, -1, 7, 3, 127},
                    {0x7fe70, 0xf, 0, 7, 0, -1, 7, 3, 127},
                    {0x100000, 0xf, 0, 7, 0, -1, 7, 3, 127},
                    {0x20000, 0x10, 0, 7, 0, -1, 7, 3, 127},
                    {0, -1, 0, 7, 0, -1, 7, 3, 127},
                    {0, 0xf, 5, 7, 0, -1, 7, 3, 127},
                    {0x10, 0, -1, 7, 0, -1, 7, 3, 127},
                    {0, 0xf, 0, 8, 0, -1, 7, 3, 127},
                    {0, 0xf, 0, -1, 0, -1, 7, 3, 127},
                    {0, 0xf, 0, 7, -1, -1, 7, 3, 127},
                    {0, 0xf, 0, 7, 0, -2, 7, 3, 127},
                    {0, 0xf, 0, 7, 5, 4, 7, 3, 127},
                    {0x40000, 0xf, 0, 7, 1, 0, 7, 3, 127},
                    {0, 0xf, 0, 7, 0, -1, 8, 3, 127},
                    {0, 0xf, 0, 7, 0, -1, 7, -1, 127},
                    {0, 0xf, 0, 7, 0, -1, 7, 3, 128}}) {
                final Sink rejected = new Sink();
                try {
                    NativeBridge.process(handle, new byte[11], false, 0, 11, 5, 2, 6,
                            2, 5000L, selection[0], selection[1], selection[2], selection[3],
                            selection[4], selection[5], selection[6], selection[7], selection[8], 1,
                            128, new double[0], 0, System.nanoTime(), rejected);
                    fail("unknown request accepted");
                } catch (final IllegalArgumentException expected) {
                    assertEquals(0, rejected.finishes.get());
                }
            }
            for (final int readLinked : new int[] {-1, 2}) {
                final Sink rejected = new Sink();
                ImageBoundaryTest.invalid(() -> NativeBridge.process(handle, new byte[11], false,
                        0, 11, 5, 2, 6, 2, 0, 0, 0xf, 0, 7, 0, -1, 7, 3, 127, readLinked,
                        128, new double[0], 0, System.nanoTime(), rejected),
                        "invalid native symbology selection");
                assertEquals(0, rejected.finishes.get());
            }
            for (final int[] selection : new int[][] {
                    {0, 0xf, 0, 7, 0, -1, 0, 0, 0},
                    {0x6e70, 0xf, 0, 7, 0, -1, 7, 3, 127},
                    {0x1ee70, 0xf, 0, 7, 0, -1, 7, 3, 127},
                    {0x10000, 0xf, 0, 7, 0, -1, 7, 3, 127},
                    {0x20000, 0, 4, 7, 0, -1, 7, 3, 127},
                    {0x20000, 0xf, 1, 7, 0, -1, 7, 3, 127},
                    {0x80000, 0xf, 0, 7, 0, -1, 7, 3, 127},
                    {0xfee70, 0xf, 0, 7, 0, -1, 7, 3, 127},
                    {0xfee70, 0xf, 0, 7, 0, -1, 3, 2, 63},
                    {0x40000, 0xf, 0, 2, 5, 5, 7, 3, 127},
                    {0x40000, 0xf, 0, 0, 0, -1, 7, 3, 127},
                    {0x40000, 0xf, 0, 7, 0, 0, 7, 3, 127},
                    {0, 0xf, 0, 7, Integer.MAX_VALUE, -1, 7, 3, 127}}) {
                final Sink valid = new Sink();
                NativeBridge.process(handle, new byte[11], false, 0, 11, 5, 2, 6,
                        2, 0, selection[0], selection[1], selection[2], selection[3],
                        selection[4], selection[5], selection[6], selection[7], selection[8], 0,
                        128, new double[0], 0, System.nanoTime(), valid);
                assertEquals(1, valid.finishes.get());
            }
            assertEquals(1, NativeBridge.executionInfo(handle)[1]);
        } finally { NativeBridge.close(handle); }
    }

    /**
     * Checks defensive immutable option snapshots, invalid raw set entries, empty-format no-search
     * behavior, Long.MAX_VALUE budgets, owner reuse after invalid input and retained result
     * stability.
     */
    @SuppressWarnings({"rawtypes", "unchecked"})
    @Test public void immutableSetsEmptyRequestsLargeBudgetsAndReuse() throws Exception {
        final DataMatrixOptions matrix = DataMatrixOptions.defaults();
        final java.util.Set<SymbologyOptions> requested = new java.util.HashSet<>();
        requested.add(matrix);
        final ScanOptions scan = ScanOptions.builder().budgetMs(5000)
                .symbologies(SymbologySelection.builder().symbologies(requested).build()).build();
        requested.clear();
        assertEquals(java.util.Collections.singleton(matrix),
                scan.getSymbologies().get().getSymbologies());
        assertThrows(UnsupportedOperationException.class, scan.getSymbologies().get()
                .getSymbologies()::clear);
        final java.util.Set raw = java.util.Collections.singleton("PDF417");
        assertThrows(IllegalArgumentException.class,
                () -> SymbologySelection.builder().symbologies(raw).build());
        final ImageBoundaryTest.Fixture fixture = ImageBoundaryTest.fixture(30);
        final ExecutionOptions execution = ExecutionOptions.builder().maxParticipants(1).build();
        try (final Scanner scanner = new Scanner(execution);
                final RegionDecoder decoder = new RegionDecoder(execution)) {
            final DecodingResult empty = scanner.scanGray(fixture.pixels, fixture.width, fixture.height,
                    fixture.width, ScanOptions.builder().budgetMs(Long.MAX_VALUE).symbologies().build());
            assertTrue(empty.isComplete()); assertTrue(empty.getBarcodes().isEmpty());
            assertEquals(Optional.of(LocalizationStop.COMPLETE), empty.getStopReason());
            assertEquals(1, empty.getExecution().getParticipantLimit());
            final DecodingResult retained = scanner.scanGray(fixture.pixels, fixture.width, fixture.height,
                    fixture.width, scan);
            ImageBoundaryTest.only(retained, fixture);
            try {
                scanner.scanGray(new byte[0], fixture.width, fixture.height, fixture.width, scan);
                fail("bad image accepted");
            } catch (final IllegalArgumentException expected) { }
            assertTrue(scanner.findRegionsGray(fixture.pixels, fixture.width, fixture.height,
                    fixture.width, LocalizationOptions.builder().budgetMs(5000).symbologies().build())
                    .getRegions().isEmpty());
            ImageBoundaryTest.only(decoder.decodeRegionsGray(fixture.pixels, fixture.width, fixture.height,
                    fixture.width, java.util.Collections.singletonList(fixture.region),
                    DecodeOptions.builder().budgetMs(5000).symbologies(matrix).build()), fixture);
            ImageBoundaryTest.only(scanner.scanGray(fixture.pixels, fixture.width, fixture.height,
                    fixture.width, scan), fixture);
            ImageBoundaryTest.only(retained, fixture);
        }
    }
}
