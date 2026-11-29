// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

package de.firehead.barry;

import java.nio.ByteBuffer;
import java.util.Arrays;

/** Sample-only same-package access to the exact RGBA conversion used by {@link ScannerAndroid}. */
public final class AndroidPixelControls {
    private static final int PREFIX = 7;
    private static final int SUFFIX = 11;
    private static final int[] GOLDENS = {76, 150, 29, 255, 165, 0};
    private static final int[][] COLORS = {
        {255, 0, 0, 255}, {0, 255, 0, 255}, {0, 0, 255, 255},
        {13, 57, 99, 0}, {255, 0, 0, 128}, {0, 0, 0, 255}
    };

    private AndroidPixelControls() { }

    /**
     * Checks actual converted bytes, buffer ownership and grow-only scratch reuse.
     *
     * <p>This bridge belongs only to the Android smoke application, not the Barry runtime artifact.
     * Expected luminances are literal independent values, not computed using Barry's scalar helper.
     * All cases use nonzero buffer positions, row padding and minimal final-row storage.
     *
     * @throws AssertionError if actual conversion, source preservation or reuse differs
     */
    public static void assertGoldens() {
        final AndroidGrayInput input = new AndroidGrayInput();
        try {
            for (int kind = 0; kind < 4; kind++) {
                final ByteBuffer large = pixels(6, 2, 29, kind);
                final byte[] converted = convert(input, large, 6, 2, 29);
                for (int x = 0; x < GOLDENS.length; x++) {
                    require((converted[x] & 255) == GOLDENS[x], "actual RGBA golden " + x);
                    require((converted[6 + x] & 255) == GOLDENS[5 - x],
                            "actual padded RGBA second row " + x);
                }
                final byte[] previous = converted.clone();
                final ByteBuffer small = pixels(3, 1, 17, kind);
                final byte[] reused = convert(input, small, 3, 1, 17);
                require(reused == converted, "smaller conversion replaced grow-only scratch");
                for (int x = 0; x < 3; x++) {
                    require((reused[x] & 255) == GOLDENS[x], "actual smaller RGBA golden " + x);
                }
                for (int i = 3; i < reused.length; i++) {
                    require(reused[i] == previous[i], "conversion wrote beyond visible output");
                }
                final byte[] restored = convert(input, large, 6, 2, 29);
                require(restored == converted, "larger conversion lost reusable scratch");
                require(Arrays.equals(previous, restored), "larger-to-smaller-to-larger bytes differ");
            }
        } finally { input.clear(); }
    }

    private static ByteBuffer pixels(final int width, final int height, final int stride,
            final int kind) {
        final int required = (height - 1) * stride + width * 4;
        final ByteBuffer buffer = kind < 2
                ? ByteBuffer.allocate(PREFIX + required + SUFFIX)
                : ByteBuffer.allocateDirect(PREFIX + required + SUFFIX);
        for (int i = 0; i < buffer.capacity(); i++) buffer.put(i, (byte) 0x6d);
        for (int y = 0; y < height; y++) {
            for (int x = 0; x < width; x++) {
                final int color = y == 0 ? x : 5 - x;
                final int pixel = PREFIX + y * stride + 4 * x;
                for (int channel = 0; channel < 4; channel++) {
                    buffer.put(pixel + channel, (byte) COLORS[color][channel]);
                }
            }
        }
        buffer.position(PREFIX);
        buffer.limit(PREFIX + required);
        return kind == 1 || kind == 3 ? buffer.asReadOnlyBuffer() : buffer;
    }

    private static byte[] convert(final AndroidGrayInput input, final ByteBuffer pixels,
            final int width, final int height, final int stride) {
        final int position = pixels.position();
        final int limit = pixels.limit();
        pixels.position(position - 2);
        pixels.mark();
        pixels.position(position);
        final ByteBuffer before = pixels.duplicate();
        before.clear();
        final byte[] bytes = new byte[before.remaining()];
        before.get(bytes);
        final byte[] converted = input.convertRgba(pixels, width, height, stride);
        require(pixels.position() == position && pixels.limit() == limit,
                "conversion changed source position or limit");
        pixels.reset();
        require(pixels.position() == position - 2, "conversion changed source mark");
        pixels.position(position);
        final ByteBuffer after = pixels.duplicate();
        after.clear();
        for (int i = 0; i < bytes.length; i++) {
            require(after.get(i) == bytes[i], "conversion changed source pixels or guards");
        }
        return converted;
    }

    private static void require(final boolean condition, final String message) {
        if (!condition) throw new AssertionError(message);
    }
}
