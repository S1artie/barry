// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

package de.firehead.barry;

import androidx.camera.core.ImageProxy;
import de.firehead.barry.input.ExecutionOptions;
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.output.DecodingResult;
import de.firehead.barry.input.LocalizationOptions;
import de.firehead.barry.output.LocalizationResult;
import java.nio.ByteBuffer;

/**
 * Scans synchronously borrowed CameraX frames in their full raw pixel coordinates.
 *
 * <p>Only {@code YUV_420_888} with a unit-stride Y plane and {@code RGBA_8888} with increasing-byte
 * R, G, B, A channels are supported. Y samples are already luminance: chroma is not inspected and
 * the Y range is not normalized. RGBA is composited over white before integer sRGB luminance
 * conversion. Crop rectangles, rotation and image information are deliberately ignored.
 *
 * <p>The caller must keep the proxy and its storage alive and unchanged until return, then remains
 * responsible for closing it. This scanner never closes the proxy or underlying image and never
 * changes buffer state. Results own their data independently of subsequent scans or closure.
 * CameraX is an application-supplied optional runtime dependency, not bundled with Barry.
 *
 * <p>Conversion and dispatch share the inherited scanner monitor. The original entry clock includes
 * monitor wait, conversion and result construction. Close drains an active call before releasing
 * the single inherited native owner and reusable conversion storage.
 */
public final class ScannerAndroid extends Scanner {
    private static final ScanOptions DEFAULT_SCAN = ScanOptions.builder().build();
    private static final LocalizationOptions DEFAULT_LOCALIZATION = LocalizationOptions.defaults();
    private final AndroidGrayInput input = new AndroidGrayInput();

    /**
     * Creates a scanner with default execution participation.
     *
     * @throws UnsatisfiedLinkError if the native library cannot be loaded
     * @throws IllegalStateException if native scanner creation fails
     */
    public ScannerAndroid() {
        super();
    }

    /**
     * Creates a scanner with the supplied execution participation limit.
     *
     * @param options immutable execution options; must not be {@code null}
     * @throws IllegalArgumentException if the options are invalid
     * @throws UnsatisfiedLinkError if the native library cannot be loaded
     * @throws IllegalStateException if native scanner creation fails
     */
    public ScannerAndroid(final ExecutionOptions options) {
        super(options);
    }

    /**
     * Scans a raw frame with an unlimited budget, at most 32 regions and all supported formats.
     *
     * @param image borrowed frame; must not be {@code null}
     * @return an independent immutable decoding snapshot in full-frame raw coordinates
     * @throws IllegalArgumentException if the frame format, dimensions or storage are invalid
     * @throws IllegalStateException if this scanner is closed or native processing fails
     */
    public DecodingResult scan(final ImageProxy image) {
        final long started = System.nanoTime();
        return scan(image, DEFAULT_SCAN, started);
    }

    /**
     * Scans a raw frame under one original-entry budget, including monitor wait and conversion.
     *
     * @param image borrowed frame; must not be {@code null}
     * @param options immutable scan options; must not be {@code null}
     * @return an independent immutable decoding snapshot in full-frame raw coordinates
     * @throws IllegalArgumentException if options, format, dimensions or storage are invalid
     * @throws IllegalStateException if this scanner is closed or native processing fails
     */
    public DecodingResult scan(final ImageProxy image, final ScanOptions options) {
        final long started = System.nanoTime();
        return scan(image, options, started);
    }

    /**
     * Validates and converts under the inherited owner monitor without restarting the entry clock.
     *
     * @param image borrowed raw frame
     * @param options scan options
     * @param started original monotonic entry time in nanoseconds
     * @return an independent immutable decoding snapshot
     */
    private synchronized DecodingResult scan(final ImageProxy image, final ScanOptions options,
            final long started) {
        requireOpen();
        if (options == null) throw new IllegalArgumentException("invalid decoding options");
        final ByteBuffer pixels = input.prepare(image);
        return scanGray(pixels, input.width, input.height, input.stride, options, started, true);
    }

    /**
     * Locates barcode bodies without decoding, using the default localization options.
     * @param image borrowed image in its untransformed pixel coordinates
     * @return independent geometry-only result
     * @throws IllegalArgumentException if the image is invalid
     * @throws IllegalStateException if closed or processing fails
     */
    public LocalizationResult findRegions(final ImageProxy image) {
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
    public LocalizationResult findRegions(final ImageProxy image, final LocalizationOptions options) {
        final long started = System.nanoTime();
        return findRegions(image, options, started);
    }

    private synchronized LocalizationResult findRegions(final ImageProxy image,
            final LocalizationOptions options, final long started) {
        requireOpen();
        if (options == null) throw new IllegalArgumentException("invalid localization options");
        final ByteBuffer pixels = input.prepare(image);
        return findRegionsGray(pixels, input.width, input.height, input.stride, options, started, true);
    }

    /** {@inheritDoc} */
    @Override
    public synchronized void close() {
        try {
            super.close();
        } finally {
            input.clear();
        }
    }
}
