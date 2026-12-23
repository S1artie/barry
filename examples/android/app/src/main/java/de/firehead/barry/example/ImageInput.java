// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
package de.firehead.barry.example;

import android.content.ContentResolver;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.media.ExifInterface;
import android.net.Uri;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.Optional;
import java.util.OptionalInt;

/** Bounds-first first-frame decoding and orientation in the scanned coordinate system. */
final class ImageInput {
    private ImageInput() { }

    static final class Frame {
        private final int width;
        private final int height;
        private final byte[] pixels;
        private final Bitmap preview;

        Frame(final int width, final int height, final byte[] pixels, final Bitmap preview) {
            this.width = width;
            this.height = height;
            this.pixels = pixels;
            this.preview = preview;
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
         * @return call-confined borrowed input, never retained by the scanner
         */
        byte[] getPixels() { return pixels; }

        /**
         * Keep the exact analyzed image paired with its results.
         * @return independent display preview; the UI retains it while displayed
         */
        Bitmap getPreview() { return preview; }
    }

    /** Loads PNG/JPEG at original resolution; only the display preview is reduced. */
    static Frame load(final ContentResolver resolver, final Uri uri) throws IOException {
        final BitmapFactory.Options options = new BitmapFactory.Options();
        options.inJustDecodeBounds = true;
        try (final InputStream in = open(resolver, uri)) {
            BitmapFactory.decodeStream(in, null, options);
        }
        validateSize(options.outWidth, options.outHeight);
        final int sourceWidth = options.outWidth;
        final int sourceHeight = options.outHeight;
        if (!"image/png".equals(options.outMimeType) && !"image/jpeg".equals(options.outMimeType)) {
            throw new IOException("Choose a PNG or JPEG image (other picker formats are unsupported).");
        }
        final OptionalInt exifOrientation = orientation(resolver, uri, "image/png".equals(options.outMimeType));
        options.inJustDecodeBounds = false;
        options.inScaled = false;
        options.inPreferredConfig = Bitmap.Config.ARGB_8888;
        final Bitmap bitmap;
        try (final InputStream in = open(resolver, uri)) {
            bitmap = BitmapFactory.decodeStream(in, null, options);
        }
        if (bitmap == null) throw new IOException("Android could not decode the first image frame.");
        try {
            final int w = bitmap.getWidth();
            final int h = bitmap.getHeight();
            validateSize(w, h);
            if (w != sourceWidth || h != sourceHeight) {
                throw new IOException("Decoded dimensions changed; choose the image again.");
            }
            final int orientation = exifOrientation.orElse(1);
            final int width = orientation >= 5 ? h : w;
            final int height = orientation >= 5 ? w : h;
            final byte[] pixels = new byte[width * height];
            final int[] row = new int[w];
            for (int y = 0; y < h; y++) {
                // getPixels supplies straight (unpremultiplied) ARGB, not bitmap storage bytes.
                bitmap.getPixels(row, 0, w, 0, y, w, 1);
                for (int x = 0; x < w; x++) {
                    final int color = row[x];
                    final int a = color >>> 24;
                    final int r = white((color >>> 16) & 255, a);
                    final int g = white((color >>> 8) & 255, a);
                    final int b = white(color & 255, a);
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
            return new Frame(width, height, pixels, preview(pixels, width, height));
        } finally {
            bitmap.recycle();
        }
    }

    private static InputStream open(final ContentResolver resolver, final Uri uri) throws IOException {
        final InputStream in = resolver.openInputStream(uri);
        if (in == null) throw new IOException("The selected document provider returned no stream.");
        return in;
    }

    private static void validateSize(final int width, final int height) throws IOException {
        if (width < 1 || height < 1 || width > 65535 || height > 65535
                || (long) width * height > 100_000_000L) {
            throw new IOException("Image limit: 1..65535 per axis and at most 100 million pixels.");
        }
    }

    private static int white(final int value, final int alpha) {
        return (value * alpha + 255 * (255 - alpha) + 127) / 255;
    }

    private static Bitmap preview(final byte[] pixels, final int width, final int height) {
        final double scale = Math.min(1.0, 1024.0 / Math.max(width, height));
        final int w = Math.max(1, (int) (width * scale));
        final int h = Math.max(1, (int) (height * scale));
        final Bitmap preview = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888);
        final int[] row = new int[w];
        for (int y = 0; y < h; y++) {
            final int sy = (int) ((long) y * height / h);
            for (int x = 0; x < w; x++) {
                final int gray = pixels[sy * width + (int) ((long) x * width / w)] & 255;
                row[x] = 0xff000000 | gray << 16 | gray << 8 | gray;
            }
            preview.setPixels(row, 0, w, 0, y, w, 1);
        }
        return preview;
    }

    // Feed EXIF to the platform JPEG reader even on API24, whose PNG EXIF support differs.
    // Container walking stops before raster bytes; encountered malformed metadata is an error.
    private static OptionalInt orientation(final ContentResolver resolver, final Uri uri,
            final boolean png)
            throws IOException {
        try (final DataInputStream in = new DataInputStream(open(resolver, uri))) {
            if (png) {
                if (in.readLong() != 0x89504e470d0a1a0aL) throw new IOException("Invalid PNG header.");
                while (true) {
                    final long length = in.readInt() & 0xffffffffL;
                    final int type = in.readInt();
                    if (length > Integer.MAX_VALUE) throw new IOException("Invalid PNG metadata length.");
                    if (type == 0x65584966) return exif(in, length);
                    if (type == 0x49444154 || type == 0x49454e44) return OptionalInt.empty();
                    skip(in, length + 4); // chunk and CRC
                }
            }
            if (in.readUnsignedShort() != 0xffd8) throw new IOException("Invalid JPEG header.");
            while (true) {
                if (in.readUnsignedByte() != 255) throw new IOException("Malformed JPEG marker.");
                int marker;
                do { marker = in.readUnsignedByte(); } while (marker == 255);
                if (marker == 0xda || marker == 0xd9) return OptionalInt.empty();
                if (marker == 1 || marker >= 0xd0 && marker <= 0xd7) continue;
                final int length = in.readUnsignedShort() - 2;
                if (length < 0) throw new IOException("Malformed JPEG segment length.");
                if (marker == 0xe1 && length >= 4) {
                    final int signature = in.readInt();
                    if (signature == 0x45786966) {
                        if (length < 6 || in.readUnsignedShort() != 0) {
                            throw new IOException("Malformed JPEG EXIF header.");
                        }
                        return exif(in, length - 6);
                    }
                    skip(in, length - 4);
                } else skip(in, length);
            }
        }
    }

    private static void skip(final InputStream in, final long count) throws IOException {
        long remaining = count;
        while (remaining > 0) {
            final long skipped = in.skip(remaining);
            if (skipped > 0) remaining -= skipped;
            else if (in.read() < 0) throw new IOException("Truncated image metadata.");
            else remaining--;
        }
    }

    private static OptionalInt exif(final DataInputStream in, final long length) throws IOException {
        if (length < 8) throw new IOException("Truncated EXIF header.");
        final byte[] header = new byte[8];
        in.readFully(header);
        final ByteBuffer data = ByteBuffer.wrap(header);
        final int order = data.getShort() & 65535;
        if (order != 0x4949 && order != 0x4d4d) throw new IOException("Invalid EXIF byte order.");
        final ByteOrder byteOrder = order == 0x4949 ? ByteOrder.LITTLE_ENDIAN : ByteOrder.BIG_ENDIAN;
        data.order(byteOrder);
        if ((data.getShort() & 65535) != 42) throw new IOException("Expected classic TIFF EXIF.");
        final long offset = data.getInt() & 0xffffffffL;
        if (offset < 8 || offset + 2 > length) throw new IOException("Invalid EXIF directory offset.");
        skip(in, offset - 8);
        final byte[] countBytes = new byte[2];
        in.readFully(countBytes);
        final int count = ByteBuffer.wrap(countBytes).order(byteOrder).getShort() & 65535;
        if (offset + 2 + 12L * count > length) throw new IOException("Truncated EXIF directory.");
        final byte[] entry = new byte[12];
        final ByteBuffer field = ByteBuffer.wrap(entry).order(byteOrder);
        Optional<byte[]> orientationEntry = Optional.empty();
        for (int i = 0; i < count; i++) {
            in.readFully(entry);
            field.position(0);
            final int tag = field.getShort() & 65535;
            final int type = field.getShort() & 65535;
            final long size = field.getInt() & 0xffffffffL;
            if (tag == 0x112) {
                final int value = field.getShort() & 65535;
                if (type != 3 || size != 1 || value < 1 || value > 8) {
                    throw new IOException("Invalid EXIF orientation field.");
                }
                if (!orientationEntry.isPresent()) orientationEntry = Optional.of(entry.clone());
            }
        }
        if (!orientationEntry.isPresent()) return OptionalInt.empty();
        // Project only the validated inline orientation entry into a small EXIF envelope.
        // This preserves arbitrarily positioned PNG IFDs without buffering metadata or relying
        // on newer Android PNG support. The platform ExifInterface interprets the copied field.
        final ByteBuffer tiff = ByteBuffer.allocate(26).order(byteOrder);
        tiff.put(header, 0, 4).putInt(8).putShort((short) 1).put(orientationEntry.get()).putInt(0);
        final ByteArrayOutputStream bytes = new ByteArrayOutputStream(40);
        try (final DataOutputStream jpeg = new DataOutputStream(bytes)) {
            jpeg.writeShort(0xffd8);
            jpeg.writeShort(0xffe1);
            jpeg.writeShort(34);
            jpeg.writeInt(0x45786966);
            jpeg.writeShort(0);
            jpeg.write(tiff.array());
            jpeg.writeShort(0xffd9);
        }
        final ExifInterface exif = new ExifInterface(new ByteArrayInputStream(bytes.toByteArray()));
        final int result = exif.getAttributeInt(ExifInterface.TAG_ORIENTATION, 0);
        if (result < 1 || result > 8) throw new IOException("Platform could not read EXIF orientation.");
        return OptionalInt.of(result);
    }
}
