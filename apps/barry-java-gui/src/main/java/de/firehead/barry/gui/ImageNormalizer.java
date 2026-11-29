// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.gui;

import java.awt.image.BufferedImage;
import java.io.File;
import java.io.IOException;
import java.util.Iterator;
import java.util.OptionalInt;
import java.util.OptionalLong;
import javax.imageio.ImageIO;
import javax.imageio.ImageReader;
import javax.imageio.stream.ImageInputStream;

/**
 * Defines the ImageIO-to-native pixel boundary independently of JNI.
 *
 * <p>The first decoded frame is converted through default sRGB8, composited over white and
 * rounded to integer luma before applying EXIF orientation. Display and native input derive
 * from the same grayscale samples; normalized coordinates have a top-left origin, x rightward
 * and y downward.
 */
final class ImageNormalizer {
    /** Published frame snapshot; callers must not mutate its pixels or display. */
    static final class Frame {
        final String source;
        final int width;
        final int height;
        final int orientation;
        final byte[] pixels;
        final BufferedImage display;
        /**
         * Retains one normalized grayscale frame and its matching display image.
         *
         * @param source display source identity
         * @param width image width in pixels
         * @param height image height in pixels
         * @param orientation EXIF transform in {@code 1..8}
         * @param pixels tightly packed fixture samples
         * @param display RGB display repeating the grayscale samples
         */
        Frame(final String source, final int width, final int height, final int orientation, final byte[] pixels, final BufferedImage display) {
            this.source = source; this.width = width; this.height = height;
            this.orientation = orientation; this.pixels = pixels; this.display = display;
        }
    }

    /**
     * Loads frame zero using an installed ImageIO reader. Without an override, use
     * metadata orientation. Values 1..8 explicitly select the EXIF transform.
     * Reader and stream resources are released even if normalization fails.
     *
     * @param file source image file
     * @param orientationOverride empty for metadata, otherwise EXIF transform in {@code 1..8}
     * @return independent normalized first-frame snapshot
     * @throws IOException if reading, metadata or image dimensions are invalid
     */
    static Frame load(final File file, final OptionalInt orientationOverride) throws IOException {
        try (final ImageInputStream input = ImageIO.createImageInputStream(file)) {
            if (input == null) throw new IOException("Cannot open image: " + file);
            final Iterator<ImageReader> readers = ImageIO.getImageReaders(input);
            if (!readers.hasNext()) throw new IOException("Unsupported ImageIO format: " + file + ". Convert to PNG or install an appropriate ImageIO reader.");
            final ImageReader reader = readers.next();
            try {
                reader.setInput(input, false, false);
                final int width = reader.getWidth(0);
                final int height = reader.getHeight(0);
                validateSize(width, height);
                final BufferedImage image = reader.read(0);
                if (image == null) throw new IOException("ImageIO reader returned no first frame: " + file);
                final int orientation = orientationOverride.isPresent()
                    ? orientationOverride.getAsInt() : exifOrientation(file).orElse(1);
                return normalize(image, orientation, file.getAbsolutePath());
            } finally { reader.dispose(); }
        }
    }

    /**
     * Rejects dimensions outside the native per-axis or total-pixel limits.
     *
     * @param width image width in pixels
     * @param height image height in pixels
     * @throws IOException if a native dimension or pixel-count limit is exceeded
     */
    private static void validateSize(final int width, final int height) throws IOException {
        if (width < 1 || height < 1 || width > 65535 || height > 65535 || (long) width * height > 100_000_000L)
            throw new IOException("Image exceeds the native image limit (65535 per dimension, 100 million pixels).");
    }

    /**
     * Produces tightly packed row-major unsigned grayscale bytes (0 black,
     * 255 white). EXIF transforms 5..8 swap dimensions; each source pixel maps
     * exactly once, with no interpolation or additional display-only rotation.
     *
     * @param image decoded image in its existing pixel coordinate system
     * @param orientation EXIF transform in {@code 1..8}
     * @param source display source identity
     * @return grayscale/display snapshot in normalized coordinates
     * @throws IOException if dimensions or orientation are outside supported limits
     */
    static Frame normalize(final BufferedImage image, final int orientation, final String source) throws IOException {
        if (orientation < 1 || orientation > 8) throw new IOException("EXIF orientation must be 1..8.");
        final int w = image.getWidth();
        final int h = image.getHeight();
        validateSize(w, h);
        final int width = orientation >= 5 ? h : w;
        final int height = orientation >= 5 ? w : h;
        final byte[] pixels = new byte[width * height];
        final BufferedImage display = new BufferedImage(width, height, BufferedImage.TYPE_INT_RGB);
        final int[] row = new int[w];
        for (int y = 0; y < h; y++) {
            // getRGB is explicitly the ImageIO color model's 8-bit default-sRGB conversion.
            image.getRGB(0, y, w, 1, row, 0, w);
            for (int x = 0; x < w; x++) {
                final int argb = row[x];
                final int a = argb >>> 24;
                final int r = white((argb >>> 16) & 255, a);
                final int g = white((argb >>> 8) & 255, a);
                final int b = white(argb & 255, a);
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
                display.setRGB(dx, dy, (gray << 16) | (gray << 8) | gray);
            }
        }
        return new Frame(source, width, height, orientation, pixels, display);
    }

    // Round straight-alpha compositing over white before computing luma, so
    // transparent color channels cannot introduce artificial dark barcode edges.
    /**
     * Composites a straight-alpha channel over white with integer rounding.
     *
     * @param channel straight color channel in {@code 0..255}
     * @param alpha opacity in {@code 0..255}
     * @return channel value in {@code 0..255}
     */
    private static int white(final int channel, final int alpha) {
        return (channel * alpha + 255 * (255 - alpha) + 127) / 255;
    }

    /**
     * Reads bounded TIFF IFD0 orientation from JPEG APP1, TIFF or PNG eXIf.
     *
     * @param file source image file
     * @return orientation in {@code 1..8}, or empty if absent
     * @throws IOException if input or encountered orientation metadata is malformed
     */
    static OptionalInt exifOrientation(final File file) throws IOException {
        try (final ImageInputStream in = ImageIO.createImageInputStream(file)) {
            if (in == null) throw new IOException("Cannot read orientation: " + file);
            final int first = in.readUnsignedShort();
            in.seek(0);
            if (first == 0x4949 || first == 0x4d4d) {
                final long size = in.length();
                return tiffOrientation(in, 0, size < 0 ? OptionalLong.empty() : OptionalLong.of(size));
            }
            if (first == 0xffd8) {
                in.seek(2);
                while (true) {
                    final int prefix = in.read();
                    if (prefix < 0) return OptionalInt.empty();
                    if (prefix != 255) throw new IOException("Malformed JPEG marker before pixel data.");
                    int marker;
                    do { marker = in.read(); } while (marker == 255);
                    if (marker < 0 || marker == 0xda || marker == 0xd9) return OptionalInt.empty();
                    if (marker == 1 || marker >= 0xd0 && marker <= 0xd7) continue;
                    final int length = in.readUnsignedShort();
                    if (length < 2) throw new IOException("Malformed JPEG segment length.");
                    final long start = in.getStreamPosition();
                    final long end = start + length - 2;
                    if (marker == 0xe1 && length >= 8 && in.readInt() == 0x45786966 && in.readUnsignedShort() == 0)
                        return tiffOrientation(in, start + 6, OptionalLong.of(end));
                    in.seek(end);
                }
            }
            if (first == 0x8950) {
                in.seek(0);
                if (in.readLong() != 0x89504e470d0a1a0aL) return OptionalInt.empty();
                while (true) {
                    final long length = Integer.toUnsignedLong(in.readInt());
                    final int type = in.readInt();
                    final long start = in.getStreamPosition();
                    if (type == 0x65584966) {
                        return tiffOrientation(in, start, OptionalLong.of(start + length));
                    }
                    if (type == 0x49444154 || type == 0x49454e44) return OptionalInt.empty();
                    if (length > Integer.MAX_VALUE) throw new IOException("Invalid PNG metadata chunk length.");
                    in.seek(start + length + 4);
                }
            }
            return OptionalInt.empty();
        }
    }

    // Read only the inline SHORT orientation in classic TIFF IFD0. Bounding the
    // directory by its enclosing metadata segment avoids wandering into pixels.
    /**
     * Reads a bounded inline SHORT orientation from classic TIFF IFD0.
     *
     * @param in open metadata stream
     * @param base TIFF header byte offset
     * @param end exclusive metadata boundary, or empty if unknown
     * @return orientation in {@code 1..8}, or empty if absent
     * @throws IOException if the directory, orientation or stream is invalid
     */
    private static OptionalInt tiffOrientation(final ImageInputStream in, final long base,
            final OptionalLong end) throws IOException {
        in.seek(base);
        final int order = in.readUnsignedShort();
        if (order != 0x4949 && order != 0x4d4d) throw new IOException("Invalid EXIF byte order.");
        in.setByteOrder(order == 0x4949 ? java.nio.ByteOrder.LITTLE_ENDIAN : java.nio.ByteOrder.BIG_ENDIAN);
        if (in.readUnsignedShort() != 42) throw new IOException("Unsupported TIFF/EXIF header (expected classic TIFF).");
        final long offset = Integer.toUnsignedLong(in.readInt());
        if (offset < 8 || end.isPresent() && base + offset + 2 > end.getAsLong()) {
            throw new IOException("Invalid EXIF directory offset.");
        }
        in.seek(base + offset);
        final int count = in.readUnsignedShort();
        final long directory = in.getStreamPosition();
        if (end.isPresent() && directory + 12L * count > end.getAsLong()) {
            throw new IOException("Truncated EXIF directory.");
        }
        for (int i = 0; i < count; i++) {
            in.seek(directory + 12L * i);
            final int tag = in.readUnsignedShort();
            final int type = in.readUnsignedShort();
            final long size = Integer.toUnsignedLong(in.readInt());
            if (tag == 0x112) {
                if (type != 3 || size != 1) throw new IOException("Invalid EXIF orientation field.");
                final int orientation = in.readUnsignedShort();
                if (orientation < 1 || orientation > 8) throw new IOException("Invalid EXIF orientation value.");
                return OptionalInt.of(orientation);
            }
        }
        return OptionalInt.empty();
    }
}
