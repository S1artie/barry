// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.examples;

import java.awt.image.BufferedImage;
import java.io.File;
import java.io.IOException;
import java.nio.ByteOrder;
import java.util.Iterator;
import java.util.OptionalInt;
import javax.imageio.ImageIO;
import javax.imageio.ImageReader;
import javax.imageio.stream.FileImageInputStream;
import javax.imageio.stream.ImageInputStream;

/** First-frame PNG/JPEG normalization, without a GUI or a second display raster. */
final class ImageInput {
    private ImageInput() { }

    /** Call-confined, tightly packed unsigned grayscale frame; pixels must not be mutated. */
    static final class Frame {
        private final int width;
        private final int height;
        private final byte[] pixels;

        /**
         * Retains the sole normalized grayscale plane.
         * @param width normalized width in pixels
         * @param height normalized height in pixels
         * @param pixels independent row-major grayscale bytes
         */
        private Frame(final int width, final int height, final byte[] pixels) {
            this.width = width;
            this.height = height;
            this.pixels = pixels;
        }

        /**
         * Width after applying image orientation.
         * @return normalized width in pixels
         */
        int getWidth() { return width; }

        /**
         * Height after applying image orientation.
         * @return normalized height in pixels
         */
        int getHeight() { return height; }

        /**
         * Borrow the grayscale raster for the synchronous scan.
         * @return call-confined borrowed pixels, not a defensive copy
         */
        byte[] getPixels() { return pixels; }
    }

    /**
     * Reads frame zero only, validating dimensions before allocating the decoded raster.
     * @param file readable PNG or JPEG file
     * @return independent normalized grayscale frame
     * @throws IOException if decoding, dimensions or encountered EXIF metadata are invalid
     */
    static Frame load(final File file) throws IOException {
        try (final ImageInputStream input = new FileImageInputStream(file)) {
            final Iterator<ImageReader> readers = ImageIO.getImageReaders(input);
            if (!readers.hasNext()) throw new IOException("Unsupported image; use PNG or JPEG: " + file);
            final ImageReader reader = readers.next();
            try {
                final String format = reader.getFormatName();
                if (!"PNG".equalsIgnoreCase(format) && !"JPEG".equalsIgnoreCase(format)
                        && !"JPG".equalsIgnoreCase(format)) {
                    throw new IOException("Unsupported image format " + format + "; use PNG or JPEG.");
                }
                reader.setInput(input, false, false);
                final int width = reader.getWidth(0);
                final int height = reader.getHeight(0);
                validateSize(width, height);
                final OptionalInt orientation = exifOrientation(file);
                final BufferedImage image = reader.read(0);
                if (image == null) throw new IOException("ImageIO returned no first frame: " + file);
                try {
                    validateSize(image.getWidth(), image.getHeight());
                    if (image.getWidth() != width || image.getHeight() != height) {
                        throw new IOException("Decoded dimensions differ from the image header.");
                    }
                    return normalize(image, orientation.orElse(1));
                } finally {
                    image.flush();
                }
            } finally {
                reader.dispose();
            }
        }
    }

    /**
     * Checks native axis and widened pixel-count limits before raster allocation.
     * @param width source width in pixels
     * @param height source height in pixels
     * @throws IOException if dimensions exceed the native limits
     */
    private static void validateSize(final int width, final int height) throws IOException {
        if (width < 1 || height < 1 || width > 65535 || height > 65535
                || (long) width * height > 100_000_000L) {
            throw new IOException("Image exceeds the limit: 1..65535 per axis, 100 million pixels.");
        }
    }

    /**
     * Composites over white and writes oriented luminance using all eight EXIF mappings.
     * @param image first decoded frame, converted row-wise through default sRGB8
     * @param orientation validated EXIF transform in {@code 1..8}
     * @return original-resolution oriented grayscale, without another RGBA or display raster
     */
    private static Frame normalize(final BufferedImage image, final int orientation) {
        final int w = image.getWidth();
        final int h = image.getHeight();
        final int width = orientation >= 5 ? h : w;
        final int height = orientation >= 5 ? w : h;
        final byte[] pixels = new byte[width * height];
        final int[] row = new int[w];
        for (int y = 0; y < h; y++) {
            image.getRGB(0, y, w, 1, row, 0, w);
            for (int x = 0; x < w; x++) {
                final int argb = row[x];
                final int alpha = argb >>> 24;
                final int r = white((argb >>> 16) & 255, alpha);
                final int g = white((argb >>> 8) & 255, alpha);
                final int b = white(argb & 255, alpha);
                final int gray = (299 * r + 587 * g + 114 * b + 500) / 1000;
                final int dx;
                final int dy;
                switch (orientation) {
                    case 2: dx = w - 1 - x; dy = y; break;
                    case 3: dx = w - 1 - x; dy = h - 1 - y; break;
                    case 4: dx = x; dy = h - 1 - y; break;
                    case 5: dx = y; dy = x; break;
                    case 6: dx = h - 1 - y; dy = x; break;
                    case 7: dx = h - 1 - y; dy = w - 1 - x; break;
                    case 8: dx = y; dy = w - 1 - x; break;
                    default: dx = x; dy = y;
                }
                pixels[dy * width + dx] = (byte) gray;
            }
        }
        return new Frame(width, height, pixels);
    }

    /**
     * Composites one straight-alpha sRGB channel over white with integer rounding.
     * @param channel channel in {@code 0..255}
     * @param alpha alpha in {@code 0..255}
     * @return composited channel in {@code 0..255}
     */
    private static int white(final int channel, final int alpha) {
        return (channel * alpha + 255 * (255 - alpha) + 127) / 255;
    }

    /**
     * Reads bounded JPEG APP1 or PNG eXIf classic-TIFF orientation before raster decoding.
     * @param file PNG or JPEG source
     * @return EXIF transform in {@code 1..8}, or empty if absent
     * @throws IOException if encountered metadata is malformed or truncated
     */
    private static OptionalInt exifOrientation(final File file) throws IOException {
        try (final ImageInputStream in = new FileImageInputStream(file)) {
            final long fileEnd = in.length();
            final int first = in.readUnsignedShort();
            if (first == 0xffd8) {
                while (true) {
                    final int prefix = in.read();
                    if (prefix != 255) throw new IOException("Malformed JPEG marker before pixel data.");
                    int marker;
                    do { marker = in.read(); } while (marker == 255);
                    if (marker < 0) throw new IOException("Truncated JPEG marker.");
                    if (marker == 0xda || marker == 0xd9) return OptionalInt.empty();
                    if (marker == 1 || marker >= 0xd0 && marker <= 0xd7) continue;
                    final int length = in.readUnsignedShort();
                    if (length < 2) throw new IOException("Malformed JPEG segment length.");
                    final long start = in.getStreamPosition();
                    final long end = start + length - 2;
                    if (end > fileEnd) throw new IOException("Truncated JPEG metadata segment.");
                    if (marker == 0xe1 && length >= 6 && in.readInt() == 0x45786966) {
                        if (length < 8 || in.readUnsignedShort() != 0) {
                            throw new IOException("Malformed JPEG EXIF header.");
                        }
                        return tiffOrientation(in, start + 6, end);
                    }
                    in.seek(end);
                }
            }
            if (first == 0x8950) {
                in.seek(0);
                if (in.readLong() != 0x89504e470d0a1a0aL) {
                    throw new IOException("Invalid PNG signature.");
                }
                while (true) {
                    final long length = Integer.toUnsignedLong(in.readInt());
                    final int type = in.readInt();
                    final long start = in.getStreamPosition();
                    if (length > Integer.MAX_VALUE || start + length + 4 > fileEnd) {
                        throw new IOException("Invalid or truncated PNG chunk length.");
                    }
                    if (type == 0x65584966) return tiffOrientation(in, start, start + length);
                    if (type == 0x49444154 || type == 0x49454e44) return OptionalInt.empty();
                    in.seek(start + length + 4);
                }
            }
            throw new IOException("Unsupported image signature; use PNG or JPEG.");
        }
    }

    /**
     * Reads only the inline SHORT orientation from a bounded classic-TIFF IFD0.
     * @param in metadata stream
     * @param base TIFF header offset
     * @param end exclusive enclosing metadata boundary
     * @return orientation in {@code 1..8}, or empty if absent
     * @throws IOException if header, directory or orientation is malformed
     */
    private static OptionalInt tiffOrientation(final ImageInputStream in, final long base,
            final long end)
            throws IOException {
        if (end - base < 8) throw new IOException("Truncated EXIF header.");
        in.seek(base);
        final int order = in.readUnsignedShort();
        if (order != 0x4949 && order != 0x4d4d) throw new IOException("Invalid EXIF byte order.");
        in.setByteOrder(order == 0x4949 ? ByteOrder.LITTLE_ENDIAN : ByteOrder.BIG_ENDIAN);
        if (in.readUnsignedShort() != 42) {
            throw new IOException("Unsupported TIFF/EXIF header; expected classic TIFF.");
        }
        final long offset = Integer.toUnsignedLong(in.readInt());
        if (offset < 8 || base + offset + 2 > end) {
            throw new IOException("Invalid EXIF directory offset.");
        }
        in.seek(base + offset);
        final int count = in.readUnsignedShort();
        final long directory = in.getStreamPosition();
        if (directory + 12L * count > end) throw new IOException("Truncated EXIF directory.");
        for (int i = 0; i < count; i++) {
            in.seek(directory + 12L * i);
            final int tag = in.readUnsignedShort();
            final int type = in.readUnsignedShort();
            final long size = Integer.toUnsignedLong(in.readInt());
            if (tag == 0x112) {
                if (type != 3 || size != 1) throw new IOException("Invalid EXIF orientation field.");
                final int orientation = in.readUnsignedShort();
                if (orientation < 1 || orientation > 8) {
                    throw new IOException("Invalid EXIF orientation value; expected 1..8.");
                }
                return OptionalInt.of(orientation);
            }
        }
        return OptionalInt.empty();
    }
}
