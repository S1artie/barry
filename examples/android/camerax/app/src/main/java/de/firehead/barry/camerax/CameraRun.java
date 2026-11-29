// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

package de.firehead.barry.camerax;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Matrix;
import android.os.Handler;
import android.os.Looper;
import androidx.camera.core.ImageAnalysis;
import androidx.camera.core.ImageProxy;
import de.firehead.barry.NativeLibrary;
import de.firehead.barry.ScannerAndroid;
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.output.DecodingResult;
import java.io.File;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.util.concurrent.Executor;

/** One binding generation. Open, analyze and the eventual close all run on the same serial lane. */
final class CameraRun implements ImageAnalysis.Analyzer {
    interface Display {
        void show(Frame frame);
        void clear();
        void error(String message, boolean terminal);
    }

    static final class Frame {
        final long timestamp;
        final Bitmap pixels;
        final Matrix bufferToView;
        final DecodingResult result;

        Frame(final long timestamp, final Bitmap pixels, final Matrix bufferToView,
                final DecodingResult result) {
            this.timestamp = timestamp;
            this.pixels = pixels;
            this.bufferToView = bufferToView;
            this.result = result;
        }
    }

    // Each change gets a new identity, even when returning to equal settings.
    private static final class Geometry {
        final Matrix sensorToView;
        Geometry(final Matrix matrix) { sensorToView = matrix == null ? null : new Matrix(matrix); }
    }

    private final Context context;
    private final Executor lane;
    private final Display display;
    private final ScanOptions options;
    private final Handler main = new Handler(Looper.getMainLooper());
    private volatile boolean accepting = true;
    private volatile Geometry geometry = new Geometry(null);
    // Lane-confined. No caller or UI access to the native owner.
    private ScannerAndroid scanner;
    private int[] argb = new int[0];
    private boolean failed;
    // Bounded presentation: at most one pending detached frame plus the one on screen.
    private Frame pending;
    private Geometry pendingGeometry;
    private String pendingError;

    CameraRun(final Context context, final Executor lane, final ScanOptions options,
            final Display display) {
        this.context = context.getApplicationContext();
        this.lane = lane;
        this.options = options;
        this.display = display;
    }

    void open(final Runnable ready) {
        lane.execute(() -> {
            if (!accepting) return;
            try {
                final File library = new File(context.getApplicationInfo().nativeLibraryDir, "libbarry.so");
                NativeLibrary.loadPackaged(library.getCanonicalFile());
                scanner = new ScannerAndroid();
                main.post(() -> { if (accepting) ready.run(); });
            } catch (final IOException | RuntimeException | UnsatisfiedLinkError error) {
                terminal("Cannot open Barry; check the AAR, ABI and extracted library: " + error);
            }
        });
    }

    // Main thread: take a copy, never share PreviewView's mutable matrix with a worker.
    void setPreviewSensorToView(final Matrix sensorToView) {
        final Matrix previous = geometry.sensorToView;
        if (sensorToView == null ? previous == null : sensorToView.equals(previous)) return;
        geometry = new Geometry(sensorToView);
        display.clear();
    }

    private static Matrix transform(final Geometry target, final ImageProxy image) {
        if (target.sensorToView == null) return null;
        final Matrix inverse = new Matrix();
        if (!image.getImageInfo().getSensorToBufferTransformMatrix().invert(inverse)) return null;
        final Matrix matrix = new Matrix();
        matrix.setConcat(target.sensorToView, inverse);
        // A singular sensor-to-view transform can't describe drawable geometry either.
        return matrix.invert(inverse) ? matrix : null;
    }

    @Override public void analyze(final ImageProxy image) {
        final Geometry captured = geometry;
        try {
            if (!accepting || failed || scanner == null) return;
            final long timestamp = image.getImageInfo().getTimestamp();
            final Matrix mapping = transform(captured, image);
            final DecodingResult result = scanner.scan(image, options); // exactly one synchronous loan
            if (!accepting || captured != geometry) return;
            final Frame frame = new Frame(timestamp, copyAnalyzedY(image), mapping, result);
            publish(captured, frame, null);
        } catch (final IllegalArgumentException invalidFrame) {
            publish(captured, null, "Invalid frame; scanner remains usable: " + invalidFrame);
        } catch (final RuntimeException | UnsatisfiedLinkError error) {
            terminal("Camera analysis failed; stop and repair or restart: " + error);
        } finally {
            image.close(); // CameraX owns frames it drops before calling this analyzer.
        }
    }

    // Called only after the public adapter has checked this configured YUV input. The image and
    // its buffer position are still borrowed. Only the independent bitmap escapes analyze().
    private Bitmap copyAnalyzedY(final ImageProxy image) {
        final int width = image.getWidth();
        final int height = image.getHeight();
        final ImageProxy.PlaneProxy y = image.getPlanes()[0];
        final ByteBuffer bytes = y.getBuffer();
        final int stride = y.getRowStride();
        final int offset = bytes.position();
        if (argb.length < width * height) argb = new int[width * height];
        int out = 0;
        for (int row = 0; row < height; row++) {
            final int start = offset + row * stride;
            for (int x = 0; x < width; x++) {
                final int gray = bytes.get(start + x) & 255;
                argb[out++] = 0xff000000 | gray * 0x010101;
            }
        }
        final Bitmap bitmap = Bitmap.createBitmap(argb, width, height, Bitmap.Config.ARGB_8888);
        bitmap.setDensity(Bitmap.DENSITY_NONE);
        return bitmap;
    }

    private synchronized void publish(final Geometry captured, final Frame frame, final String error) {
        if (!accepting || geometry != captured) return;
        final boolean schedule = pendingGeometry == null;
        pendingGeometry = captured;
        pending = frame;
        pendingError = error;
        if (schedule) main.post(this::deliver);
    }

    private void deliver() {
        final Frame frame;
        final Geometry captured;
        final String error;
        synchronized (this) {
            frame = pending;
            captured = pendingGeometry;
            pending = null;
            error = pendingError;
            pendingError = null;
            pendingGeometry = null;
        }
        if (!accepting || captured != geometry) return;
        if (error != null) display.error(error, false);
        else display.show(frame);
    }

    private void terminal(final String message) {
        failed = true;
        main.post(() -> { if (accepting) display.error(message, true); });
    }

    // Main: call first, before detaching the CameraX analyzer and unbinding its group.
    void invalidate() {
        accepting = false;
        synchronized (this) { pending = null; }
        display.clear();
    }

    // Main: enqueue *after* unbinding; never wait for an admitted scan on the UI thread.
    void drainAndClose() {
        lane.execute(() -> {
            if (scanner != null) {
                scanner.close();
                scanner = null;
            }
            argb = new int[0];
        });
    }
}
