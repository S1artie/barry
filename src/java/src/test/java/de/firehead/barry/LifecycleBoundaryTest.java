// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry;

import de.firehead.barry.symbologies.Symbology;
import java.awt.image.BufferedImage;
import java.util.Collections;
import java.util.Optional;
import java.util.Set;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.Callable;
import java.util.concurrent.FutureTask;
import de.firehead.barry.input.DecodeOptions;
import de.firehead.barry.output.LocalizationResult;
import java.util.concurrent.atomic.AtomicReference;
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.input.LocalizationOptions;
import de.firehead.barry.output.DecodingResult;
import de.firehead.barry.output.LocalizationStop;
import org.junit.Test;
import static org.junit.Assert.*;

/** Real JNI owner synchronization controls, coordinated without replacement decoder results. */
public class LifecycleBoundaryTest {
    private static void awaitBlocked(final Thread thread) throws Exception {
        final long until = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
        while (thread.getState() != Thread.State.BLOCKED && thread.isAlive()
                && System.nanoTime() < until) Thread.yield();
        assertEquals(Thread.State.BLOCKED, thread.getState());
    }

    private static void noFailure(final AtomicReference<Throwable> failure) {
        if (failure.get() != null) throw new AssertionError(failure.get());
    }

    private static void deadline(final DecodingResult result) {
        assertEquals(Optional.of(LocalizationStop.DEADLINE), result.getStopReason());
        assertFalse(result.isComplete());
        assertTrue(result.getBarcodes().isEmpty());
        assertTrue("entry clock was reset", result.getElapsedMs() >= 20);
    }

    private static <T> T afterMonitorWait(final Object owner, final Callable<T> operation) throws Exception {
        final FutureTask<T> result = new FutureTask<T>(operation);
        final Thread call = new Thread(result, "platform-entry-clock");
        synchronized (owner) {
            call.start();
            awaitBlocked(call);
            Thread.sleep(25);
        }
        return result.get(5, TimeUnit.SECONDS);
    }

    private static void localizationDeadline(final LocalizationResult result) {
        assertEquals(Optional.of(LocalizationStop.DEADLINE), result.getStopReason());
        assertFalse(result.isComplete());
        assertTrue(result.getRegions().isEmpty());
        assertTrue(result.getElapsedMs() >= 20);
    }

    @Test public void offsetAndPlatformRegionCallsKeepTheirOriginalClocks() throws Exception {
        final ScanOptions scan = ScanOptions.builder().budgetMs(1).build();
        final DecodeOptions decode = DecodeOptions.builder().budgetMs(1).build();
        final LocalizationOptions find = LocalizationOptions.builder().budgetMs(1).build();
        final byte[] data = new byte[7 + 7 * 11 + 8];
        final BufferedImage image = new BufferedImage(8, 8, BufferedImage.TYPE_INT_RGB);
        final java.util.List<Region> none = Collections.emptyList();
        try (final ScannerAWT scanner = new ScannerAWT(); final RegionDecoder raw = new RegionDecoder();
                final RegionDecoderAWT awt = new RegionDecoderAWT()) {
            deadline(afterMonitorWait(scanner, () -> scanner.scanGray(data, 7, 8, 8, 11, scan)));
            localizationDeadline(afterMonitorWait(scanner, () -> scanner.findRegionsGray(data, 7, 8, 8, 11, find)));
            deadline(afterMonitorWait(raw, () -> raw.decodeRegionsGray(data, 7, 8, 8, 11, none, decode)));
            localizationDeadline(afterMonitorWait(scanner, () -> scanner.findRegions(image, find)));
            final DecodingResult expired = afterMonitorWait(awt, () -> awt.decodeRegions(image, none, decode));
            deadline(expired);
            assertEquals(0.0, expired.getLocalizationMs(), 0.0);
            assertTrue(awt.decodeRegions(image, none).isComplete());
        }
    }

    @Test public void originalEntryIncludesMonitorWaitAndCrossThreadReuse() throws Exception {
        final Scanner scanner = new Scanner();
        final byte[] pixels = new byte[64];
        final AtomicReference<DecodingResult> result = new AtomicReference<DecodingResult>();
        final AtomicReference<Throwable> failure = new AtomicReference<Throwable>();
        final Thread call = new Thread(() -> {
            try {
                result.set(scanner.scanGray(pixels, 8, 8, 8,
                        ScanOptions.builder().budgetMs(1).build()));
            }
            catch (final Throwable thrown) { failure.set(thrown); }
        }, "jni-monitor-clock");
        try {
            synchronized (scanner) {
                call.start();
                awaitBlocked(call);
                Thread.sleep(25);
            }
            call.join(5000);
            assertFalse(call.isAlive());
            noFailure(failure);
            deadline(result.get());
            assertTrue(scanner.scanGray(pixels, 8, 8, 8,
                    ScanOptions.builder().budgetMs(1).build()).getBarcodes().isEmpty());
            assertTrue(scanner.findRegionsGray(pixels, 8, 8, 8,
                    LocalizationOptions.builder().budgetMs(1).build()).getRegions().isEmpty());
        } finally { scanner.close(); }
    }

    @Test public void awtOriginalEntryIncludesMonitorWait() throws Exception {
        try (final ScannerAWT scanner = new ScannerAWT()) {
            final BufferedImage image = new BufferedImage(8, 8, BufferedImage.TYPE_INT_RGB);
            final AtomicReference<DecodingResult> result = new AtomicReference<DecodingResult>();
            final AtomicReference<Throwable> failure = new AtomicReference<Throwable>();
            final Thread call = new Thread(() -> {
                try { result.set(scanner.scan(image, ScanOptions.builder().budgetMs(1).build())); }
                catch (final Throwable thrown) { failure.set(thrown); }
            }, "awt-monitor-clock");
            synchronized (scanner) {
                call.start();
                awaitBlocked(call);
                Thread.sleep(25);
            }
            call.join(5000);
            assertFalse(call.isAlive());
            noFailure(failure);
            deadline(result.get());
        }
    }

    @Test public void awtPreprocessingConsumesBudgetAndSerializesClose() throws Exception {
        final ScanOptions scan = ScanOptions.builder().budgetMs(1).build();
        final DecodeOptions decode = DecodeOptions.builder().budgetMs(1).build();
        try (final ScannerAWT scanner = new ScannerAWT()) {
            conversionAndClose(image -> scanner.scan(image, scan), scanner::close, "scanner is closed");
        }
        try (final RegionDecoderAWT decoder = new RegionDecoderAWT()) {
            conversionAndClose(image -> decoder.decodeRegions(image, Collections.<Region>emptyList(), decode),
                    decoder::close, "region decoder is closed");
        }
    }

    private static void conversionAndClose(
            final java.util.function.Function<BufferedImage, DecodingResult> operation,
            final Runnable close, final String closedMessage) throws Exception {
        final CountDownLatch entered = new CountDownLatch(1);
        final CountDownLatch proceed = new CountDownLatch(1);
        final AtomicBoolean completed = new AtomicBoolean();
        final AtomicBoolean closed = new AtomicBoolean();
        final AtomicReference<Throwable> failure = new AtomicReference<Throwable>();
        final AtomicReference<DecodingResult> result = new AtomicReference<DecodingResult>();
        final BufferedImage image = new BufferedImage(8, 8, BufferedImage.TYPE_INT_ARGB_PRE) {
            @Override public int[] getRGB(final int x, final int y, final int width, final int height,
                    final int[] pixels, final int offset, final int stride) {
                if (y == 0) {
                    entered.countDown();
                    try { assertTrue(proceed.await(5, TimeUnit.SECONDS)); }
                    catch (final InterruptedException interrupted) {
                        Thread.currentThread().interrupt();
                        throw new AssertionError(interrupted);
                    }
                }
                return super.getRGB(x, y, width, height, pixels, offset, stride);
            }
        };
        final Thread call = new Thread(() -> {
            try {
                result.set(operation.apply(image));
                completed.set(true);
            } catch (final Throwable thrown) { failure.compareAndSet(null, thrown); }
        }, "awt-conversion-clock");
        final Thread closer = new Thread(() -> {
            try { close.run(); closed.set(true); }
            catch (final Throwable thrown) { failure.compareAndSet(null, thrown); }
        }, "awt-conversion-close");
        try {
            call.start();
            assertTrue(entered.await(5, TimeUnit.SECONDS));
            closer.start();
            awaitBlocked(closer);
            assertFalse(closed.get());
            Thread.sleep(25);
            proceed.countDown();
            call.join(5000);
            closer.join(5000);
            assertFalse(call.isAlive());
            assertFalse(closer.isAlive());
            noFailure(failure);
            assertTrue(completed.get());
            assertTrue(closed.get());
            deadline(result.get());
            try { operation.apply(image); fail("closed owner accepted image"); }
            catch (final IllegalStateException expected) {
                assertEquals(closedMessage, expected.getMessage());
            }
        } finally { proceed.countDown(); close.run(); }
    }

    @Test public void closeWaitsForRealCallAndOtherOwnerSurvives() throws Exception {
        final ImageBoundaryTest.Fixture fixture = ImageBoundaryTest.fixture(0);
        final Scanner scanner = new Scanner();
        final Set<Symbology> supported = scanner.getSupportedSymbologies();
        final CountDownLatch entered = new CountDownLatch(1);
        final CountDownLatch proceed = new CountDownLatch(1);
        final AtomicReference<Throwable> failure = new AtomicReference<Throwable>();
        final AtomicBoolean completed = new AtomicBoolean();
        final AtomicBoolean closed = new AtomicBoolean();
        final AtomicReference<DecodingResult> retained = new AtomicReference<DecodingResult>();
        final Thread call = new Thread(() -> {
            synchronized (scanner) {
                entered.countDown();
                try {
                    assertTrue(proceed.await(5, TimeUnit.SECONDS));
                    retained.set(scanner.scanGray(fixture.pixels, fixture.width,
                            fixture.height, fixture.width));
                    completed.set(true);
                } catch (final Throwable thrown) { failure.compareAndSet(null, thrown); }
            }
        }, "jni-active-scan");
        final Thread closer = new Thread(() -> {
            try {
                scanner.close();
                assertTrue("close overtook active call", completed.get());
                closed.set(true);
            } catch (final Throwable thrown) { failure.compareAndSet(null, thrown); }
        }, "jni-concurrent-close");
        try (final RegionDecoder independent = new RegionDecoder()) {
            call.start();
            assertTrue(entered.await(5, TimeUnit.SECONDS));
            closer.start();
            awaitBlocked(closer);
            assertFalse(closed.get());
            proceed.countDown();
            call.join(30000);
            closer.join(30000);
            assertFalse(call.isAlive());
            assertFalse(closer.isAlive());
            noFailure(failure);
            assertTrue(closed.get());
            ImageBoundaryTest.only(retained.get(), fixture);
            assertTrue(independent.decodeRegionsGray(fixture.pixels, fixture.width, fixture.height,
                    fixture.width, Collections.<Region>emptyList()).isComplete());
            scanner.close();
            assertFalse(supported.isEmpty());
            assertSame(supported, scanner.getSupportedSymbologies());
            try {
                scanner.scanGray(fixture.pixels, fixture.width, fixture.height, fixture.width);
                fail("closed scanner accepted call");
            } catch (final IllegalStateException expected) {
                assertEquals("scanner is closed", expected.getMessage());
            }
        } finally { proceed.countDown(); scanner.close(); }
    }

    @Test public void standaloneOwnerMovesBetweenJavaThreadsAndClosesIdempotently() throws Exception {
        final RegionDecoder decoder = new RegionDecoder();
        final Set<Symbology> supported = decoder.getSupportedSymbologies();
        final AtomicReference<Throwable> failure = new AtomicReference<Throwable>();
        final Thread call = new Thread(() -> {
            try {
                final DecodingResult result = decoder.decodeRegionsGray(new byte[16], 4, 4, 4,
                        Collections.<Region>emptyList());
                assertTrue(result.isComplete());
                assertEquals(Optional.of(LocalizationStop.COMPLETE), result.getStopReason());
                assertEquals(0.0, result.getLocalizationMs(), 0.0);
            } catch (final Throwable thrown) { failure.set(thrown); }
        });
        call.start();
        call.join(5000);
        assertFalse(call.isAlive());
        noFailure(failure);
        decoder.close();
        decoder.close();
        assertFalse(supported.isEmpty());
        assertSame(supported, decoder.getSupportedSymbologies());
        try {
            decoder.decodeRegionsGray(new byte[16], 4, 4, 4, Collections.<Region>emptyList());
            fail("closed decoder accepted call");
        } catch (final IllegalStateException expected) {
            assertEquals("region decoder is closed", expected.getMessage());
        }
    }
}
