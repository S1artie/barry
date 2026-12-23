// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
package de.firehead.barry.camerax;

import static org.junit.Assert.*;

import android.content.Context;
import android.graphics.Color;
import android.graphics.Matrix;
import android.os.Looper;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.output.Barcode;
import de.firehead.barry.symbologies.Symbology;
import java.io.DataInputStream;
import java.util.Arrays;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import org.junit.Test;
import org.junit.runner.RunWith;

/** Exercises real CameraX frame analysis on ART without a lens or permission prompt. */
@RunWith(AndroidJUnit4.class)
public final class CameraFixtureTest {
    private static final class Display implements CameraRun.Display {
        private final CountDownLatch shown = new CountDownLatch(1);
        private CameraRun.Frame frame;
        private String failure;

        /** {@inheritDoc} */
        @Override public void show(final CameraRun.Frame value) {
            frame = value;
            shown.countDown();
        }

        /** {@inheritDoc} */
        @Override public void clear() { frame = null; }

        /** {@inheritDoc} */
        @Override public void error(final String message, final boolean terminal) {
            failure = message;
            shown.countDown();
        }
    }

    /**
     * Invalidates a borrowed frame mid-call and rejects the late delivery after an equal transform.
     *
     * @throws Exception if the runtime cannot be opened or the worker fails
     */
    @Test public void staleAndExpiredFrames() throws Exception {
        final Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        final byte[] pixels = new byte[ControlledFrame.WIDTH * ControlledFrame.HEIGHT];
        final CountDownLatch entered = new CountDownLatch(1);
        final CountDownLatch resume = new CountDownLatch(1);
        final ControlledFrame stale = new ControlledFrame(pixels, 8, false, false, entered, resume);
        final ControlledFrame current = new ControlledFrame(pixels, 9, false, false, null, null);
        final Display display = new Display();
        final ExecutorService worker = Executors.newSingleThreadExecutor();
        final CameraRun run = new CameraRun(context, worker, ScanOptions.builder().budgetMs(1).build(), display);
        final CountDownLatch ready = new CountDownLatch(1);
        try {
            run.open(ready::countDown);
            assertTrue(ready.await(30, TimeUnit.SECONDS));
            final java.util.concurrent.Future<?> pending = worker.submit(() -> run.analyze(stale));
            assertTrue(entered.await(10, TimeUnit.SECONDS));
            run.setPreviewSensorToView(new Matrix());
            run.setPreviewSensorToView(null);
            resume.countDown();
            pending.get(30, TimeUnit.SECONDS);
            InstrumentationRegistry.getInstrumentation().waitForIdleSync();
            assertEquals(1, stale.releases());
            assertEquals(1, display.shown.getCount());
            worker.submit(() -> run.analyze(current)).get(30, TimeUnit.SECONDS);
            assertTrue(display.shown.await(30, TimeUnit.SECONDS));
            assertNull(display.failure);
            assertEquals(1, current.releases());
            assertEquals(9, display.frame.timestamp);
            assertFalse(display.frame.result.isComplete());
            assertEquals("DEADLINE", display.frame.result.getStopReason().get().name());
            assertTrue(display.frame.result.getBarcodes().isEmpty());
        } finally {
            resume.countDown();
            run.invalidate();
            run.drainAndClose();
            worker.shutdown();
            assertTrue(worker.awaitTermination(30, TimeUnit.SECONDS));
        }
    }

    /**
     * Checks row padding, nonzero offset, raw crop coordinates, rotation and proxy release.
     *
     * @throws Exception if the application cannot read the asset or start the camera worker
     */
    @Test public void paddedY() throws Exception {
        final Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        final byte[] pixels = new byte[ControlledFrame.WIDTH * ControlledFrame.HEIGHT];
        Arrays.fill(pixels, (byte) 255);
        try (final DataInputStream input = new DataInputStream(context.getAssets().open("barry.gray"))) {
            for (int y = 0; y < 100; y++) input.readFully(pixels, (y + 300) * ControlledFrame.WIDTH, 405);
        }
        final ControlledFrame image = new ControlledFrame(pixels, 7, false, false, null, null);
        final Display display = new Display();
        final ExecutorService worker = Executors.newSingleThreadExecutor();
        final CameraRun run = new CameraRun(context, worker, ScanOptions.defaults(), display);
        final CountDownLatch ready = new CountDownLatch(1);
        try {
            run.open(ready::countDown);
            assertTrue(ready.await(30, TimeUnit.SECONDS));
            final Matrix preview = new Matrix();
            preview.setRotate(90);
            run.setPreviewSensorToView(preview);
            worker.submit(() -> {
                assertNotSame(Looper.getMainLooper(), Looper.myLooper());
                run.analyze(image);
            }).get(30, TimeUnit.SECONDS);
            assertEquals(1, image.releases());
            assertTrue(display.shown.await(30, TimeUnit.SECONDS));
            assertNull(display.failure);
            final CameraRun.Frame frame = display.frame;
            assertEquals(7, frame.timestamp);
            assertEquals(ControlledFrame.WIDTH, frame.pixels.getWidth());
            assertEquals(Color.WHITE, frame.pixels.getPixel(0, 0)); // proxy storage is now poisoned
            assertEquals(1, frame.result.getBarcodes().size());
            final Barcode read = frame.result.getBarcodes().get(0);
            assertEquals(Symbology.CODE_39, read.getSymbology());
            assertEquals("BARRY", read.getText().get());
            final float[] point = {2, 13};
            frame.bufferToView.mapPoints(point);
            assertArrayEquals(new float[] {-4, 20}, point, 0.001f);
        } finally {
            run.invalidate();
            run.drainAndClose();
            worker.shutdown();
            assertTrue(worker.awaitTermination(30, TimeUnit.SECONDS));
        }
    }
}
