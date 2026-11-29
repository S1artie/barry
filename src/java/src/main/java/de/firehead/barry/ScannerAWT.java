// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry;

import java.awt.image.BufferedImage;
import de.firehead.barry.input.ExecutionOptions;
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.output.DecodingResult;
import de.firehead.barry.input.LocalizationOptions;
import de.firehead.barry.output.LocalizationResult;

/**
 * Scans AWT images in their existing pixel coordinates with one inherited native owner.
 *
 * <p>No file loading or EXIF transformation occurs. Standard byte-gray samples are borrowed
 * unchanged, including padded subimages. Verified nonpremultiplied standard color storage is
 * converted directly; other color models use row-wise {@link BufferedImage#getRGB} conversion
 * to default sRGB. Alpha composites over white before integer luminance conversion.
 *
 * <p>Keep images/storage unchanged until synchronous return. Conversion scratch is reused and
 * serialized with processing and close; inputs are never retained. Conversion and monitor wait
 * consume the original public-entry budget. Results remain valid after reuse and close.
 */
public final class ScannerAWT extends Scanner {
    private static final ScanOptions DEFAULT_SCAN = ScanOptions.defaults();
    private static final LocalizationOptions DEFAULT_LOCALIZATION = LocalizationOptions.defaults();
    private final AwtGrayInput input = new AwtGrayInput();

    /**
     * Creates one native owner with automatic execution allocation, outside scan budgets.
     * @throws UnsatisfiedLinkError if native loading or capabilities are incompatible
     * @throws IllegalStateException if assembly or worker initialization fails
     */
    public ScannerAWT() { super(); }

    /**
     * Creates one native owner with explicit execution allocation, outside scan budgets.
     * @param options nonnull caller-inclusive execution allocation
     * @throws IllegalArgumentException if options is null
     * @throws UnsatisfiedLinkError if native loading or capabilities are incompatible
     * @throws IllegalStateException if assembly or worker initialization fails
     */
    public ScannerAWT(final ExecutionOptions options) { super(options); }

    /**
     * Scans an image without a timeout, using all supported formats and at most32 regions.
     * @param image nonnull borrowed image in its existing coordinate system
     * @return independent immutable complete or partial decoded result
     * @throws IllegalArgumentException if image dimensions or storage are invalid
     * @throws IllegalStateException if closed or native processing fails
     */
    public DecodingResult scan(final BufferedImage image) {
        final long started = System.nanoTime();
        return scan(image, DEFAULT_SCAN, started);
    }

    /**
     * Scans an image with one original budget covering wait, conversion and native processing.
     * @param image nonnull borrowed image, not retained after return
     * @param options nonnull budget, formats and region limit
     * @return independent immutable complete or partial decoded result
     * @throws IllegalArgumentException if image, storage or options are invalid
     * @throws IllegalStateException if closed or native processing fails
     */
    public DecodingResult scan(final BufferedImage image, final ScanOptions options) {
        final long started = System.nanoTime();
        return scan(image, options, started);
    }

    private synchronized DecodingResult scan(final BufferedImage image, final ScanOptions options,
            final long started) {
        requireOpen();
        if (options == null) throw new IllegalArgumentException("invalid decoding options");
        final byte[] pixels = input.prepare(image);
        return scanGray(pixels, input.offset, input.width, input.height, input.stride,
                options, started);
    }

    /**
     * Locates barcode bodies without decoding, using the default localization options.
     * @param image borrowed image in its untransformed pixel coordinates
     * @return independent geometry-only result
     * @throws IllegalArgumentException if the image is invalid
     * @throws IllegalStateException if closed or processing fails
     */
    public LocalizationResult findRegions(final BufferedImage image) {
        final long started = System.nanoTime();
        return findRegions(image, DEFAULT_LOCALIZATION, started);
    }

    /**
     * Locates without decoding; the budget includes monitor wait and pixel preparation.
     * @param image borrowed image in its untransformed pixel coordinates
     * @param options nonnull localization options
     * @return independent geometry-only result, possibly partial
     * @throws IllegalArgumentException if the image or options are invalid
     * @throws IllegalStateException if closed or processing fails
     */
    public LocalizationResult findRegions(final BufferedImage image, final LocalizationOptions options) {
        final long started = System.nanoTime();
        return findRegions(image, options, started);
    }

    private synchronized LocalizationResult findRegions(final BufferedImage image,
            final LocalizationOptions options, final long started) {
        requireOpen();
        if (options == null) throw new IllegalArgumentException("invalid localization options");
        final byte[] pixels = input.prepare(image);
        return findRegionsGray(pixels, input.offset, input.width, input.height, input.stride,
                options, started);
    }

    /**
     * {@inheritDoc}
     * <p>Clears reusable conversion buffers even if native destruction fails.
     */
    @Override public synchronized void close() {
        try { super.close(); } finally {
            input.clear();
        }
    }
}
