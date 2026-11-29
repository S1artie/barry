// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry;

import java.awt.image.BufferedImage;
import java.awt.image.ComponentSampleModel;
import java.awt.image.DataBuffer;
import java.awt.image.DataBufferByte;
import java.awt.image.DataBufferInt;
import java.awt.image.Raster;
import java.awt.image.SinglePixelPackedSampleModel;
import java.util.Arrays;

/** Per-owner AWT conversion scratch. Only primitive layout facts survive a borrowed input. */
final class AwtGrayInput {
    private static final int[] RGB_MASKS = {0xff0000, 0xff00, 0xff};
    private static final int[] ARGB_MASKS = {0xff0000, 0xff00, 0xff, 0xff000000};
    private static final int[] BGR_BANDS = {2, 1, 0};
    private static final int[] ABGR_BANDS = {3, 2, 1, 0};
    private static final byte[] EMPTY_GRAYSCALE = new byte[0];
    private static final int[] EMPTY_ROW = new int[0];
    private byte[] grayscale = EMPTY_GRAYSCALE;
    private int[] row = EMPTY_ROW;
    int width;
    int height;
    int offset;
    int stride;

    // Return the borrowed or converted samples only to the enclosing synchronous operation.
    byte[] prepare(final BufferedImage image) {
        if (image == null) throw new IllegalArgumentException("image required");
        width = image.getWidth();
        height = image.getHeight();
        FacadeSupport.validateImage(Long.MAX_VALUE, width, height, width);
        final Raster raster = image.getRaster();
        final DataBuffer buffer = raster.getDataBuffer();
        if (image.getType() == BufferedImage.TYPE_BYTE_GRAY && buffer instanceof DataBufferByte
                && buffer.getNumBanks() == 1
                && raster.getSampleModel() instanceof ComponentSampleModel) {
            final ComponentSampleModel model = (ComponentSampleModel) raster.getSampleModel();
            final int[] bands = model.getBandOffsets();
            final int[] banks = model.getBankIndices();
            if (model.getPixelStride() == 1 && bands.length == 1 && banks[0] == 0) {
                final byte[] samples = ((DataBufferByte) buffer).getData();
                final long first = componentOrigin(raster, model, buffer) + bands[0];
                if (window(samples.length, first, width, height, model.getScanlineStride(), 1)) {
                    offset = (int) first;
                    stride = model.getScanlineStride();
                    return samples;
                }
            }
        }
        final int count = width * height;
        if (grayscale.length < count) grayscale = new byte[count];
        offset = 0;
        stride = width;
        if (directInts(image, raster, buffer, width, height)
                || directBytes(image, raster, buffer, width, height)) return grayscale;
        if (row.length < width) row = new int[width];
        for (int y = 0; y < height; y++) {
            image.getRGB(0, y, width, 1, row, 0, width);
            for (int x = 0; x < width; x++) grayscale[y * width + x] = grayArgb(row[x]);
        }
        return grayscale;
    }

    private boolean directInts(final BufferedImage image, final Raster raster,
            final DataBuffer buffer, final int width, final int height) {
        final int type = image.getType();
        if ((type != BufferedImage.TYPE_INT_RGB && type != BufferedImage.TYPE_INT_ARGB)
                || image.isAlphaPremultiplied() || !(buffer instanceof DataBufferInt)
                || buffer.getNumBanks() != 1
                || !(raster.getSampleModel() instanceof SinglePixelPackedSampleModel)) return false;
        final SinglePixelPackedSampleModel model =
                (SinglePixelPackedSampleModel) raster.getSampleModel();
        final int[] expected = type == BufferedImage.TYPE_INT_RGB ? RGB_MASKS : ARGB_MASKS;
        if (!Arrays.equals(expected, model.getBitMasks())) return false;
        final int[] samples = ((DataBufferInt) buffer).getData();
        final long first = buffer.getOffset()
                + (long) (raster.getMinY() - raster.getSampleModelTranslateY())
                        * model.getScanlineStride()
                + (raster.getMinX() - raster.getSampleModelTranslateX());
        final int line = model.getScanlineStride();
        if (!window(samples.length, first, width, height, line, 1)) return false;
        for (int y = 0; y < height; y++) {
            final int source = (int) first + y * line;
            for (int x = 0; x < width; x++) {
                final int argb = samples[source + x];
                grayscale[y * width + x] = type == BufferedImage.TYPE_INT_RGB
                        ? (byte) FacadeSupport.gray(argb >>> 16 & 255, argb >>> 8 & 255,
                                argb & 255, 255) : grayArgb(argb);
            }
        }
        return true;
    }

    private boolean directBytes(final BufferedImage image, final Raster raster,
            final DataBuffer buffer, final int width, final int height) {
        final int type = image.getType();
        if ((type != BufferedImage.TYPE_3BYTE_BGR && type != BufferedImage.TYPE_4BYTE_ABGR)
                || image.isAlphaPremultiplied() || !(buffer instanceof DataBufferByte)
                || buffer.getNumBanks() != 1
                || !(raster.getSampleModel() instanceof ComponentSampleModel)) return false;
        final ComponentSampleModel model = (ComponentSampleModel) raster.getSampleModel();
        final int pixel = type == BufferedImage.TYPE_3BYTE_BGR ? 3 : 4;
        final int[] bands = model.getBandOffsets();
        final int[] expected = pixel == 3 ? BGR_BANDS : ABGR_BANDS;
        if (model.getPixelStride() != pixel || !Arrays.equals(expected, bands)) return false;
        for (final int bank : model.getBankIndices()) if (bank != 0) return false;
        final byte[] samples = ((DataBufferByte) buffer).getData();
        final long first = componentOrigin(raster, model, buffer);
        final int line = model.getScanlineStride();
        if (!window(samples.length, first, width, height, line, pixel)) return false;
        for (int y = 0; y < height; y++) {
            for (int x = 0; x < width; x++) {
                final int source = (int) first + y * line + x * pixel;
                grayscale[y * width + x] = (byte) FacadeSupport.gray(
                        samples[source + bands[0]] & 255, samples[source + bands[1]] & 255,
                        samples[source + bands[2]] & 255,
                        pixel == 4 ? samples[source + bands[3]] & 255 : 255);
            }
        }
        return true;
    }

    private static long componentOrigin(final Raster raster, final ComponentSampleModel model,
            final DataBuffer buffer) {
        return buffer.getOffset()
                + (long) (raster.getMinY() - raster.getSampleModelTranslateY())
                        * model.getScanlineStride()
                + (long) (raster.getMinX() - raster.getSampleModelTranslateX())
                        * model.getPixelStride();
    }

    private static boolean window(final int length, final long first, final int width,
            final int height, final int line, final int pixel) {
        return first >= 0 && line >= (long) width * pixel
                && first + (height - 1L) * line + (long) width * pixel <= length;
    }

    private static byte grayArgb(final int argb) {
        return (byte) FacadeSupport.gray(argb >>> 16 & 255, argb >>> 8 & 255,
                argb & 255, argb >>> 24);
    }

    void clear() {
        grayscale = EMPTY_GRAYSCALE;
        row = EMPTY_ROW;
    }
}
