// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry;

import android.graphics.ImageFormat;
import android.graphics.PixelFormat;
import androidx.camera.core.ImageProxy;
import java.nio.ByteBuffer;

/** Per-owner raw Y/RGBA preparation. Borrowed planes are returned locally, never retained. */
final class AndroidGrayInput {
    private static final ByteBuffer EMPTY = ByteBuffer.allocate(0);
    private ByteBuffer packed = EMPTY;
    int width;
    int height;
    int stride;

    ByteBuffer prepare(final ImageProxy image) {
        if (image == null) throw new IllegalArgumentException("image required");
        width = image.getWidth();
        height = image.getHeight();
        FacadeSupport.validateImage(Long.MAX_VALUE, width, height, width);
        final int format = image.getFormat();
        final boolean yuv = format == ImageFormat.YUV_420_888;
        if (!yuv && format != PixelFormat.RGBA_8888) {
            throw new IllegalArgumentException("unsupported image format: " + format);
        }
        final ImageProxy.PlaneProxy[] planes = image.getPlanes();
        if (planes == null || planes.length != (yuv ? 3 : 1) || planes[0] == null) {
            throw new IllegalArgumentException("invalid image plane");
        }
        final ImageProxy.PlaneProxy plane = planes[0];
        final ByteBuffer buffer = plane.getBuffer();
        stride = plane.getRowStride();
        final int channels = yuv ? 1 : 4;
        final long rowBytes = (long) channels * width;
        if (buffer == null || plane.getPixelStride() != channels || stride < rowBytes) {
            throw new IllegalArgumentException("invalid image plane");
        }
        final long required = (height - 1L) * stride + rowBytes;
        if (required > buffer.remaining()) {
            throw new IllegalArgumentException("image buffer too small");
        }
        if (yuv && (buffer.isDirect() || buffer.hasArray())) return buffer;
        final int position = buffer.position();
        if (yuv) {
            final byte[] scratch = packedPixels(width * height);
            for (int y = 0; y < height; y++) {
                final int row = position + y * stride;
                final int output = y * width;
                for (int x = 0; x < width; x++) {
                    scratch[output + x] = buffer.get(row + x);
                }
            }
        } else {
            convertRgba(buffer, width, height, stride);
        }
        stride = width;
        return packed;
    }

    private byte[] packedPixels(final int count) {
        if (packed.capacity() < count) packed = ByteBuffer.allocate(count);
        packed.limit(count);
        return packed.array();
    }

    // Called only for a validated window under the owner monitor.
    byte[] convertRgba(final ByteBuffer buffer, final int width, final int height, final int stride) {
        final byte[] scratch = packedPixels(width * height);
        final int position = buffer.position();
        for (int y = 0; y < height; y++) {
            final int row = position + y * stride;
            final int output = y * width;
            for (int x = 0; x < width; x++) {
                final int pixel = row + 4 * x;
                scratch[output + x] = (byte) FacadeSupport.gray(buffer.get(pixel) & 255,
                        buffer.get(pixel + 1) & 255, buffer.get(pixel + 2) & 255,
                        buffer.get(pixel + 3) & 255);
            }
        }
        return scratch;
    }

    void clear() { packed = EMPTY; }
}
