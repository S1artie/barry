// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
package example;

import android.content.res.AssetManager;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import java.io.IOException;
import java.io.InputStream;

/** Converts the unscaled, already oriented fixture to tightly packed luma. */
final class Pixels {
    private Pixels() { }

    static byte[] read(final AssetManager assets) throws IOException {
        final Bitmap bitmap;
        try (final InputStream in = assets.open("barry.png")) {
            bitmap = BitmapFactory.decodeStream(in);
        }
        if (bitmap == null) throw new IOException("PNG decoding failed");
        try {
            if (bitmap.getWidth() != 405 || bitmap.getHeight() != 100) {
                throw new IOException("Expected a 405 x 100 fixture");
            }
            return convert(bitmap);
        } finally {
            bitmap.recycle();
        }
    }

    private static int overWhite(final int channel, final int alpha) {
        return (channel * alpha + 255 * (255 - alpha) + 127) / 255;
    }

    static byte[] convert(final Bitmap bitmap) {
        final int width = bitmap.getWidth();
        final int height = bitmap.getHeight();
        final byte[] gray = new byte[Math.multiplyExact(width, height)];
        final int[] row = new int[width];
        for (int y = 0; y < height; y++) {
            // Straight ARGB, independent of bitmap row padding and native byte order.
            bitmap.getPixels(row, 0, width, 0, y, width, 1);
            for (int x = 0; x < width; x++) {
                final int pixel = row[x];
                final int alpha = pixel >>> 24;
                final int r = overWhite((pixel >>> 16) & 255, alpha);
                final int g = overWhite((pixel >>> 8) & 255, alpha);
                final int b = overWhite(pixel & 255, alpha);
                gray[y * width + x] = (byte) ((299 * r + 587 * g + 114 * b + 500) / 1000);
            }
        }
        return gray;
    }
}
