// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

package de.firehead.barry.camerax;

import static org.junit.Assert.*;

import android.app.Instrumentation;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.Matrix;
import android.view.View;
import android.view.ViewTreeObserver;
import android.widget.TextView;
import androidx.test.core.app.ActivityScenario;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import de.firehead.barry.Scanner;
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.input.symbologies.EanUpcOptions;
import de.firehead.barry.output.Barcode;
import java.io.DataInputStream;
import java.math.BigInteger;
import java.security.MessageDigest;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.Test;
import org.junit.runner.RunWith;

/** Real AAR, native scan, activity window and ART. The camera producer alone is controlled. */
@RunWith(AndroidJUnit4.class)
public final class CameraRecipeTest {
    private static final String EXPECTED = "4004282542797";
    // Deterministic correctness control, not a performance threshold for a particular emulator.
    private static final ScanOptions OPTIONS = ScanOptions.builder().symbologies(EanUpcOptions.defaults()).build();
    private final Instrumentation instrument = InstrumentationRegistry.getInstrumentation();

    private byte[] pixels() throws Exception {
        final byte[] raw = new byte[ControlledFrame.WIDTH * ControlledFrame.HEIGHT];
        try (final DataInputStream in = new DataInputStream(instrument.getContext()
                .getAssets().open("ean_13-000000.gray"))) {
            in.readFully(raw);
            assertEquals(-1, in.read());
        }
        final byte[] digest = MessageDigest.getInstance("SHA-256").digest(raw);
        assertEquals("public fixture normalized SHA-256",
                "cb745b6da5deb58da0de719c7a35d4ec7a65be6ba11cc0b68887f24057c8dfef",
                String.format(Locale.ROOT, "%064x", new BigInteger(1, digest)));
        return raw;
    }

    private static void await(final CountDownLatch event, final String label) throws Exception {
        assertTrue(label, event.await(30, TimeUnit.SECONDS));
    }

    private static final class Projection {
        final int[] screen = new int[2];
        final int width;
        final int height;
        final float scale;
        final float left;
        final float top;
        final Matrix sensorToView = new Matrix();

        Projection(final View view) {
            view.getLocationOnScreen(screen);
            width = view.getWidth();
            height = view.getHeight();
            scale = .84f * Math.min(width / 768f, height / 1024f);
            assertTrue("need a shown camera viewport", scale > 0);
            left = (width - 768 * scale) / 2;
            top = (height - 1024 * scale) / 2;
            // Includes sensor crop translation and unequal buffer scales. After 90 degree
            // rotation and a front mirror the expected raw->view is (left+s*y, top+s*x).
            sensorToView.setValues(new float[] {0, scale / 4, left + 12 * scale,
                    scale / 2, 0, top - 8 * scale, 0, 0, 1});
        }

        int x(final double rawY) { return screen[0] + Math.round(left + scale * (float) rawY); }
        int y(final double rawX) { return screen[1] + Math.round(top + scale * (float) rawX); }
    }

    private static View analyzed(final CameraActivity activity) {
        return activity.getWindow().getDecorView().findViewWithTag("analyzed");
    }

    private String status(final ActivityScenario<CameraActivity> scenario) {
        instrument.waitForIdleSync();
        final AtomicReference<String> observed = new AtomicReference<>();
        scenario.onActivity(a -> observed.set(((TextView) a.getWindow().getDecorView()
                .findViewWithTag("status")).getText().toString()));
        return observed.get();
    }

    private Bitmap screenshot(final ActivityScenario<CameraActivity> scenario) throws Exception {
        final CountDownLatch drawn = new CountDownLatch(1);
        scenario.onActivity(a -> {
            final View view = analyzed(a);
            view.getViewTreeObserver().addOnDrawListener(new ViewTreeObserver.OnDrawListener() {
                @Override public void onDraw() {
                    view.post(() -> {
                        view.getViewTreeObserver().removeOnDrawListener(this);
                        drawn.countDown();
                    });
                }
            });
            view.invalidate();
        });
        await(drawn, "no displayed draw");
        instrument.getUiAutomation().waitForIdle(100, 5000);
        final Bitmap window = instrument.getUiAutomation().takeScreenshot();
        assertNotNull("requires an unlocked, visible device window", window);
        return window.getConfig() == Bitmap.Config.ARGB_8888 ? window
                : window.copy(Bitmap.Config.ARGB_8888, false);
    }

    private static boolean green(final int rgb) {
        return Color.green(rgb) > 180 && Color.red(rgb) < 70 && Color.blue(rgb) < 70;
    }

    private static boolean greenNear(final Bitmap window, final int x, final int y) {
        for (int dy = -4; dy <= 4; dy++) for (int dx = -4; dx <= 4; dx++) {
            if (green(window.getPixel(x + dx, y + dy))) return true;
        }
        return false;
    }

    private static void noInk(final Bitmap window, final Projection p) {
        final int[] row = new int[p.width];
        for (int y = 0; y < p.height; y++) {
            window.getPixels(row, 0, p.width, p.screen[0], p.screen[1] + y, p.width, 1);
            for (final int pixel : row) if (green(pixel)) fail("stale overlay");
        }
    }

    private static final class Ingress {
        final CameraActivity activity;
        final CameraRun run;
        final Projection projection;
        Ingress(final CameraActivity activity, final CountDownLatch ready) {
            this.activity = activity;
            projection = new Projection(analyzed(activity));
            run = activity.openRun(OPTIONS, ready::countDown);
            run.setPreviewSensorToView(projection.sensorToView);
        }
        Future<?> deliver(final ControlledFrame frame) {
            return activity.lane.submit(() -> run.analyze(frame));
        }
    }

    private Ingress open(final ActivityScenario<CameraActivity> scenario) throws Exception {
        final CountDownLatch layout = new CountDownLatch(1);
        scenario.onActivity(a -> {
            final View view = analyzed(a);
            if (view.getWidth() > 0 && view.getHeight() > 0) layout.countDown();
            else view.addOnLayoutChangeListener(new View.OnLayoutChangeListener() {
                @Override public void onLayoutChange(final View v, final int l, final int t, final int r,
                        final int b, final int ol, final int ot, final int or, final int ob) {
                    if (r > l && b > t) {
                        v.removeOnLayoutChangeListener(this);
                        layout.countDown();
                    }
                }
            });
        });
        await(layout, "no visible camera stage");
        final CountDownLatch ready = new CountDownLatch(1);
        final AtomicReference<Ingress> ingress = new AtomicReference<>();
        scenario.onActivity(a -> ingress.set(new Ingress(a, ready)));
        if (!ready.await(30, TimeUnit.SECONDS)) fail("owner did not open: " + status(scenario));
        return ingress.get();
    }

    private static ControlledFrame frame(final byte[] raw, final long id) {
        return new ControlledFrame(raw, id, false, false, null, null);
    }

    private static void finished(final Future<?> operation) throws Exception {
        operation.get(30, TimeUnit.SECONDS);
    }

    @Test public void shownStillAndFourCornersMatchAfterProxyRelease() throws Exception {
        final byte[] raw = pixels();
        try (final ActivityScenario<CameraActivity> scenario = ActivityScenario.launch(CameraActivity.class)) {
            final Ingress input = open(scenario);
            final ControlledFrame shortY = new ControlledFrame(raw, 21, true, false, null, null);
            finished(input.deliver(shortY));
            assertEquals(1, shortY.releases());
            assertTrue(status(scenario).contains("Invalid frame"));
            final ControlledFrame good = frame(raw, 22);
            finished(input.deliver(good));
            assertEquals(1, good.releases());
            final String shown = status(scenario);
            assertTrue(shown, shown.contains("Frame 22") && shown.contains(EXPECTED));
            final double[] corners;
            // Independent comparable packed input: native fit is not the generator's ideal box.
            try (final Scanner reference = new Scanner()) {
                final List<Barcode> reads = reference.scanGray(raw, 1024, 768, 1024, OPTIONS).getBarcodes();
                assertEquals(1, reads.size());
                assertEquals(EXPECTED, reads.get(0).getText().get());
                corners = reads.get(0).getCorners();
            }
            final Projection p = input.projection;
            final Bitmap shownWindow = screenshot(scenario);
            for (int i = 0; i < 8; i += 2) {
                assertTrue("corner " + i / 2, greenNear(shownWindow, p.x(corners[i + 1]), p.y(corners[i])));
            }
            // One row through the off-center bars. Check both tones on the actual shown pixels,
            // not just matrix arithmetic or a separately rendered offscreen bitmap.
            int dark = 0;
            int light = 0;
            final int margin = 1 + (int) Math.ceil(1 / p.scale);
            for (int x = 300; x < 900; x++) {
                final int tone = raw[500 * 1024 + x] & 255;
                if (tone != 0 && tone != 255) continue;
                boolean flat = true;
                for (int dx = -margin; dx <= margin && flat; dx++) flat = (raw[500 * 1024 + x + dx] & 255) == tone;
                if (!flat) continue;
                final int actual = shownWindow.getPixel(p.x(500), p.y(x));
                assertTrue("Y at " + x + ": " + actual, Math.abs(Color.red(actual) - tone) < 25);
                if (tone == 0) dark++; else light++;
            }
            assertTrue("need actual dark and light barcode samples", dark > 0 && light > 0);
            final ControlledFrame singular = new ControlledFrame(raw, 23, false, true, null, null);
            finished(input.deliver(singular));
            assertEquals(1, singular.releases());
            assertTrue(status(scenario).contains(EXPECTED));
            noInk(screenshot(scenario), p);
            scenario.onActivity(a -> input.run.setPreviewSensorToView(null));
            final ControlledFrame missing = frame(raw, 24);
            finished(input.deliver(missing));
            assertEquals(1, missing.releases());
            assertTrue(status(scenario).contains("Frame 24"));
            noInk(screenshot(scenario), p);
        }
    }

    @Test public void viewportChangeAndRapidStopDrainWithoutStaleDelivery() throws Exception {
        final byte[] raw = pixels();
        try (final ActivityScenario<CameraActivity> scenario = ActivityScenario.launch(CameraActivity.class)) {
            final Ingress old = open(scenario);
            final CountDownLatch reading = new CountDownLatch(1);
            final CountDownLatch resize = new CountDownLatch(1);
            final ControlledFrame oldGeometry = new ControlledFrame(raw, 31, false, false, reading, resize);
            final Future<?> oldScan = old.deliver(oldGeometry);
            try {
                await(reading, "did not enter native adapter");
                scenario.onActivity(a -> {
                    old.run.setPreviewSensorToView(null);
                    old.run.setPreviewSensorToView(old.projection.sensorToView); // equal values, new identity
                });
            } finally { resize.countDown(); }
            finished(oldScan);
            assertEquals(1, oldGeometry.releases());
            assertFalse(status(scenario).contains("Frame 31"));

            final ControlledFrame visible = frame(raw, 32);
            finished(old.deliver(visible));
            assertEquals(1, visible.releases());
            assertTrue(status(scenario).contains("Frame 32"));
            final CountDownLatch entered = new CountDownLatch(1);
            final CountDownLatch resume = new CountDownLatch(1);
            final ControlledFrame inFlight = new ControlledFrame(raw, 33, false, false, entered, resume);
            final Future<?> closingScan = old.deliver(inFlight);
            final AtomicBoolean obsoleteReady = new AtomicBoolean();
            final CountDownLatch ready = new CountDownLatch(1);
            final AtomicReference<Ingress> restarted = new AtomicReference<>();
            try {
                await(entered, "in-flight frame not admitted");
                scenario.onActivity(a -> {
                    a.stopCapture("Stopped by user");
                    a.openRun(OPTIONS, () -> obsoleteReady.set(true));
                    a.stopCapture("Stop before asynchronous startup");
                    restarted.set(new Ingress(a, ready));
                });
                // Main returned despite the scan being deliberately blocked. No UI join; the new
                // owner cannot open before the old one drains on the shared serial executor.
                assertEquals(0, inFlight.releases());
                assertEquals(1, ready.getCount());
                noInk(screenshot(scenario), old.projection);
            } finally { resume.countDown(); }
            finished(closingScan);
            assertEquals(1, inFlight.releases());
            await(ready, "restarted generation not ready");
            final ControlledFrame stale = frame(raw, 34);
            finished(old.deliver(stale));
            assertEquals(1, stale.releases());
            assertEquals(0, stale.accesses());
            assertFalse(obsoleteReady.get());
            assertFalse(status(scenario).contains("Frame"));
            final ControlledFrame current = frame(raw, 35);
            finished(restarted.get().deliver(current));
            assertEquals(1, current.releases());
            assertTrue(status(scenario).contains("Frame 35"));
        }
    }

    @Test public void deniedDecisionLeavesStoppedRetryableScreen() {
        try (final ActivityScenario<CameraActivity> scenario = ActivityScenario.launch(CameraActivity.class)) {
            final CountDownLatch requests = new CountDownLatch(2);
            scenario.onActivity(a -> {
                // Inject the permission decision at its boundary, never request or grant it on device.
                a.requestCamera(false, requests::countDown);
                a.permissionResult(false);
                a.requestCamera(false, requests::countDown);
                a.permissionResult(false);
            });
            assertEquals(0, requests.getCount());
            final String message = status(scenario);
            assertTrue(message, message.contains("not granted") && message.contains("Start to retry"));
        }
    }
}
