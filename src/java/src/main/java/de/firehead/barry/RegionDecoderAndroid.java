// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry;

import androidx.camera.core.ImageProxy;
import java.nio.ByteBuffer;
import java.util.List;
import java.util.Set;
import de.firehead.barry.input.DecodeOptions;
import de.firehead.barry.input.ExecutionOptions;
import de.firehead.barry.output.DecodingResult;
import de.firehead.barry.output.ExecutionInfo;
import de.firehead.barry.symbologies.Symbology;

/**
 * Decodes supplied quadrilaterals with one CNN-free {@link RegionDecoder}.
 * Pixel preparation follows {@link ScannerAndroid}; the caller retains and closes the proxy.
 * Keep the image, its storage and the supplied region list unchanged until return.
 * Calls and close serialize; monitor wait, conversion and result copying count toward the budget.
 * No input is retained, and results remain valid after close.
 */
public final class RegionDecoderAndroid implements AutoCloseable {
    private static final DecodeOptions DEFAULT_DECODE = DecodeOptions.defaults();
    private final AndroidGrayInput input = new AndroidGrayInput();
    private final RegionDecoder decoder;

    /**
     * Creates a supplied-region owner with automatic execution allocation.
     * @throws UnsatisfiedLinkError if native loading or capabilities are incompatible
     * @throws IllegalStateException if worker initialization fails
     */
    public RegionDecoderAndroid() { this(ExecutionOptions.defaults()); }

    /**
     * Creates a supplied-region owner outside operation budgets, without a localization CNN.
     * @param options nonnull caller-inclusive execution allocation
     * @throws IllegalArgumentException if options are null or invalid
     * @throws UnsatisfiedLinkError if native loading or capabilities are incompatible
     * @throws IllegalStateException if worker initialization fails
     */
    public RegionDecoderAndroid(final ExecutionOptions options) { decoder = new RegionDecoder(options); }

    /**
     * Returns negotiated capabilities, including after close.
     * @return immutable set of supported barcode families
     */
    public Set<Symbology> getSupportedSymbologies() { return decoder.getSupportedSymbologies(); }

    /**
     * Returns allocation and latest operation participation without scanning.
     * @return independent execution snapshot
     * @throws IllegalStateException if closed or native facts are invalid
     */
    public synchronized ExecutionInfo getExecutionInfo() { return decoder.getExecutionInfo(); }

    /**
     * Decodes supplied regions with an unlimited budget and all supported families.
     * @param image nonnull borrowed image in its existing coordinates
     * @param regions up to 128 convex quadrilaterals in those coordinates; may be empty
     * @return independent result with zero localization time
     * @throws IllegalArgumentException if the image or regions are invalid
     * @throws IllegalStateException if closed or native processing fails
     */
    public DecodingResult decodeRegions(final ImageProxy image, final List<Region> regions) {
        final long started = System.nanoTime();
        return decodeRegions(image, regions, DEFAULT_DECODE, started);
    }

    /**
     * Decodes supplied regions without relocalizing. A previous find call has a separate budget.
     * @param image nonnull borrowed image in its existing coordinates
     * @param regions up to 128 convex quadrilaterals in those coordinates; may be empty
     * @param options nonnull budget and format selection
     * @return independent complete or partial result with zero localization time
     * @throws IllegalArgumentException if the image, regions or options are invalid
     * @throws IllegalStateException if closed or native processing fails
     */
    public DecodingResult decodeRegions(final ImageProxy image, final List<Region> regions,
            final DecodeOptions options) {
        final long started = System.nanoTime();
        return decodeRegions(image, regions, options, started);
    }

    private synchronized DecodingResult decodeRegions(final ImageProxy image,
            final List<Region> regions, final DecodeOptions options, final long started) {
        decoder.requireOpen();
        if (options == null) throw new IllegalArgumentException("decoding options required");
        final ByteBuffer pixels = input.prepare(image);
        return decoder.decodeRegionsGray(pixels, input.width, input.height, input.stride,
                regions, options, started, true);
    }

    /**
     * Drains the active call, closes the decoder and discards reusable conversion buffers.
     * Repeated close is harmless.
     * @throws IllegalStateException if native destruction or worker joining fails
     */
    @Override public synchronized void close() {
        try { decoder.close(); } finally { input.clear(); }
    }
}
