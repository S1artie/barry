// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

package de.firehead.barry.camerax;

import android.graphics.ImageFormat;
import android.graphics.Matrix;
import android.graphics.Rect;
import android.media.Image;
import androidx.camera.core.ImageInfo;
import androidx.camera.core.ImageProxy;
import androidx.camera.core.ImmutableImageInfo;
import androidx.camera.core.impl.TagBundle;
import java.nio.ByteBuffer;
import java.util.Arrays;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

/** Test-owned YUV ingress. Poisoning on release catches any view that still borrows the proxy. */
final class ControlledFrame implements ImageProxy {
    static final int WIDTH = 1024;
    static final int HEIGHT = 768;
    private static final int STRIDE = WIDTH + 9;
    private static final int OFFSET = 11;
    private static final byte[] NEUTRAL_CHROMA = new byte[WIDTH / 2 * (HEIGHT / 2)];
    static { Arrays.fill(NEUTRAL_CHROMA, (byte) 128); }
    private final byte[] storage = new byte[OFFSET + (HEIGHT - 1) * STRIDE + WIDTH];
    private final ImageInfo info;
    private final PlaneProxy[] planes;
    private final AtomicInteger releases = new AtomicInteger();
    private final AtomicInteger accesses = new AtomicInteger();

    ControlledFrame(final byte[] raw, final long timestamp, final boolean shortBuffer,
            final boolean singular, final CountDownLatch entered, final CountDownLatch resume) {
        for (int y = 0; y < HEIGHT; y++) {
            System.arraycopy(raw, y * WIDTH, storage, OFFSET + y * STRIDE, WIDTH);
        }
        final Matrix sensorToBuffer = new Matrix();
        sensorToBuffer.setValues(new float[] {0.5f, 0, -8, 0, singular ? 0 : 0.25f, 12, 0, 0, 1});
        info = ImmutableImageInfo.create(TagBundle.emptyBundle(), timestamp, 90, sensorToBuffer, 0);
        final ByteBuffer buffer = ByteBuffer.wrap(storage, OFFSET,
                storage.length - OFFSET - (shortBuffer ? 1 : 0));
        final PlaneProxy y = new PlaneProxy() {
            @Override public int getPixelStride() { return 1; }
            @Override public int getRowStride() { return STRIDE; }
            @Override public ByteBuffer getBuffer() {
                if (releases.get() != 0) throw new AssertionError("borrow after release");
                if (accesses.getAndIncrement() == 0 && entered != null) {
                    entered.countDown();
                    try {
                        if (!resume.await(20, TimeUnit.SECONDS)) throw new AssertionError("UI blocked on scan");
                    } catch (final InterruptedException failure) {
                        throw new AssertionError(failure);
                    }
                }
                return buffer;
            }
        };
        final PlaneProxy chroma = new PlaneProxy() {
            @Override public int getPixelStride() { return 1; }
            @Override public int getRowStride() { return WIDTH / 2; }
            @Override public ByteBuffer getBuffer() {
                if (releases.get() != 0) throw new AssertionError("borrow after release");
                return ByteBuffer.wrap(NEUTRAL_CHROMA).asReadOnlyBuffer();
            }
        };
        planes = new PlaneProxy[] {y, chroma, chroma};
    }

    int releases() { return releases.get(); }
    int accesses() { return accesses.get(); }
    @Override public int getWidth() { return WIDTH; }
    @Override public int getHeight() { return HEIGHT; }
    @Override public Rect getCropRect() { return new Rect(80, 32, 980, 710); }
    @Override public void setCropRect(final Rect rect) { throw new AssertionError("unexpected crop"); }
    @Override public int getFormat() { return ImageFormat.YUV_420_888; }
    @Override public ImageInfo getImageInfo() { return info; }
    @Override public PlaneProxy[] getPlanes() { return planes; }
    @Override public Image getImage() { throw new AssertionError("camera hardware not required"); }
    @Override public void close() {
        if (releases.incrementAndGet() != 1) throw new AssertionError("double release");
        Arrays.fill(storage, (byte) 127);
    }
}
