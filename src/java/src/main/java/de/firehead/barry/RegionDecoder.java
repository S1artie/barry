// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry;

import de.firehead.barry.symbologies.Symbology;
import java.nio.ByteBuffer;
import java.util.List;
import java.util.OptionalLong;
import java.util.Set;
import de.firehead.barry.input.DecodeOptions;
import de.firehead.barry.input.ExecutionOptions;
import de.firehead.barry.internal.NativeBridge;
import de.firehead.barry.internal.NativeResultAssembly;
import de.firehead.barry.internal.SelectionWords;
import de.firehead.barry.output.DecodingResult;
import de.firehead.barry.output.ExecutionInfo;

/**
 * Synchronous supplied-geometry decoder that initializes no CNN.
 *
 * <p>Input follows {@link Scanner}'s borrowed grayscale contract. Up to 128 nonnull convex
 * quadrilaterals, including an empty list, are accepted. Corners may extend outside the image;
 * absolute area must exceed {@code 1e-9} square pixels. Either winding is canonicalized clockwise
 * from the topmost then leftmost vertex. Descriptive bounds do not influence decoding.
 *
 * <p>Calls and close serialize per owner. Do not mutate borrowed pixels, regions or buffer state
 * until return. Returned results own their storage after reuse/close. Explicit budgets include
 * validation, monitor wait and result finalization. An absent budget is unlimited; localization
 * time is zero. Invalid arguments leave the owner reusable; other processing failures close it.
 */
public final class RegionDecoder implements AutoCloseable {
    private static final DecodeOptions DEFAULT_DECODE = DecodeOptions.defaults();
    private final int supportedMask;
    private final double[] inputs = new double[128 * 8];
    private OptionalLong handle;

    /**
     * Initializes reusable supplied-region resources with automatic execution allocation.
     * @throws UnsatisfiedLinkError if native loading or capabilities are incompatible
     * @throws IllegalStateException if result assembly or worker initialization fails
     */
    public RegionDecoder() { this(ExecutionOptions.defaults()); }

    /**
     * Initializes native supplied-region resources outside operation budgets, without a CNN.
     * @param options nonnull caller-inclusive execution allocation
     * @throws IllegalArgumentException if options is null
     * @throws UnsatisfiedLinkError if native loading or capabilities are incompatible
     * @throws IllegalStateException if result assembly or worker initialization fails
     */
    public RegionDecoder(final ExecutionOptions options) {
        if (options == null) throw new IllegalArgumentException("execution options required");
        SelectionWords.initialize();
        NativeResultAssembly.initialize();
        NativeLibrary.load();
        supportedMask = NativeBridge.supportedSymbologyMask();
        FacadeSupport.supported(supportedMask);
        final long created = NativeBridge.create(false, options.getMaxParticipants().orElse(0));
        if (created == 0) throw new IllegalStateException("unable to initialize decoding workers");
        handle = OptionalLong.of(created);
    }

    /**
     * Decodes supplied quadrilaterals in borrowed grayscale without a timeout.
     * @param data array borrowed from index zero
     * @param width image width in pixels, {@code 1..65535}
     * @param height image height in pixels, {@code 1..65535}
     * @param stride bytes per row, at least width
     * @param regions nonnull list of at most128 valid quadrilaterals
     * @return independent immutable complete or partial result with zero localization time
     * @throws IllegalArgumentException if image, regions or options are invalid
     * @throws IllegalStateException if closed or native processing fails
     */
    public DecodingResult decodeRegionsGray(final byte[] data, final int width,
            final int height, final int stride, final List<Region> regions) {
        final long started = System.nanoTime();
        return decodeRegionsGray(data, 0, width, height, stride, regions,
                DEFAULT_DECODE, started);
    }

    /**
     * Decodes supplied quadrilaterals in borrowed grayscale with explicit options.
     * @param data array borrowed from index zero
     * @param width image width in pixels, {@code 1..65535}
     * @param height image height in pixels, {@code 1..65535}
     * @param stride bytes per row, at least width
     * @param regions nonnull list of at most128 valid quadrilaterals
     * @param options nonnull budget and format selection
     * @return independent immutable complete or partial result with zero localization time
     * @throws IllegalArgumentException if image, regions or options are invalid
     * @throws IllegalStateException if closed or native processing fails
     */
    public DecodingResult decodeRegionsGray(final byte[] data, final int width,
            final int height, final int stride, final List<Region> regions, final DecodeOptions options) {
        final long started = System.nanoTime();
        return decodeRegionsGray(data, 0, width, height, stride, regions,
                options, started);
    }

    /**
     * Decodes supplied quadrilaterals in borrowed grayscale without a timeout.
     * @param data borrowed backing array
     * @param offset index of the first submitted pixel; corners are relative to this window
     * @param width image width in pixels, {@code 1..65535}
     * @param height image height in pixels, {@code 1..65535}
     * @param stride bytes per row, at least width
     * @param regions nonnull list of at most128 valid quadrilaterals
     * @return independent immutable complete or partial result with zero localization time
     * @throws IllegalArgumentException if image, regions or options are invalid
     * @throws IllegalStateException if closed or native processing fails
     */
    public DecodingResult decodeRegionsGray(final byte[] data, final int offset, final int width,
            final int height, final int stride, final List<Region> regions) {
        final long started = System.nanoTime();
        return decodeRegionsGray(data, offset, width, height, stride, regions,
                DEFAULT_DECODE, started);
    }

    /**
     * Decodes supplied quadrilaterals in borrowed grayscale with explicit options.
     * @param data borrowed backing array
     * @param offset index of the first submitted pixel; corners are relative to this window
     * @param width image width in pixels, {@code 1..65535}
     * @param height image height in pixels, {@code 1..65535}
     * @param stride bytes per row, at least width
     * @param regions nonnull list of at most128 valid quadrilaterals
     * @param options nonnull budget and format selection
     * @return independent immutable complete or partial result with zero localization time
     * @throws IllegalArgumentException if image, regions or options are invalid
     * @throws IllegalStateException if closed or native processing fails
     */
    public DecodingResult decodeRegionsGray(final byte[] data, final int offset, final int width,
            final int height, final int stride, final List<Region> regions, final DecodeOptions options) {
        final long started = System.nanoTime();
        return decodeRegionsGray(data, offset, width, height, stride, regions,
                options, started);
    }

    synchronized DecodingResult decodeRegionsGray(final byte[] data, final int offset, final int width,
            final int height, final int stride, final List<Region> regions,
            final DecodeOptions options, final long started) {
        final long current = requireOpen();
        if (options == null) throw new IllegalArgumentException("decoding options required");
        final int length = FacadeSupport.validateArray(data, offset, width, height, stride);
        return decode(current, data, false, offset, length, width, height, stride, regions, options, started);
    }

    private DecodingResult decode(final long current, final Object data, final boolean direct,
            final int offset, final int length, final int width, final int height, final int stride,
            final List<Region> regions, final DecodeOptions options, final long started) {
        final OptionalLong budgetMs = options.getBudgetMs();
        final SelectionWords selection = FacadeSupport.selection(options.getSymbologies());
        final int mask = FacadeSupport.resolveMask(selection.enabledMask, supportedMask);
        if (regions == null || regions.size() > 128)
            throw new IllegalArgumentException("at most 128 decoding regions required");
        final int count = regions.size();
        for (int i = 0; i < count; i++) {
            final Region region = regions.get(i);
            if (region == null) throw new IllegalArgumentException("invalid decoding region");
            region.copyCanonicalCornersTo(inputs, i * 8);
        }
        try {
            final NativeResultAssembly output = NativeResultAssembly.create(selection);
            NativeBridge.process(current, data, direct, offset, length, width, height, stride,
                    2, budgetMs.orElse(0L),
                    mask, selection.eanUpcSubtypes, selection.supplementPolicy,
                    selection.itfSubtypes, selection.itfMinLength, selection.itfMaxLength,
                    selection.qrSubtypes, selection.pdf417Subtypes, selection.dataBarSubtypes,
                    selection.dataBarReadLinkedComponent,
                    128, inputs, count, started, output);
            return output.decoding(started, budgetMs);
        } catch (final IllegalArgumentException failure) {
            throw failure;
        } catch (final RuntimeException | Error failure) {
            try { close(); } catch (final RuntimeException | Error closeFailure) {
                if (failure != closeFailure) failure.addSuppressed(closeFailure);
            }
            throw failure;
        }
    }

    /**
     * Decodes supplied quadrilaterals in borrowed grayscale without a timeout.
     * @param data direct buffer borrowed at its current position
     * @param width image width in pixels, {@code 1..65535}
     * @param height image height in pixels, {@code 1..65535}
     * @param stride bytes per row, at least width
     * @param regions nonnull list of at most128 valid quadrilaterals
     * @return independent immutable complete or partial result with zero localization time
     * @throws IllegalArgumentException if image, regions or options are invalid
     * @throws IllegalStateException if closed or native processing fails
     */
    public DecodingResult decodeRegionsGray(final ByteBuffer data, final int width,
            final int height, final int stride, final List<Region> regions) {
        final long started = System.nanoTime();
        return decodeRegionsGray(data, width, height, stride, regions,
                DEFAULT_DECODE, started, false);
    }

    /**
     * Decodes supplied quadrilaterals in borrowed grayscale with explicit options.
     * @param data direct buffer borrowed at its current position
     * @param width image width in pixels, {@code 1..65535}
     * @param height image height in pixels, {@code 1..65535}
     * @param stride bytes per row, at least width
     * @param regions nonnull list of at most128 valid quadrilaterals
     * @param options nonnull budget and format selection
     * @return independent immutable complete or partial result with zero localization time
     * @throws IllegalArgumentException if image, regions or options are invalid
     * @throws IllegalStateException if closed or native processing fails
     */
    public DecodingResult decodeRegionsGray(final ByteBuffer data, final int width,
            final int height, final int stride, final List<Region> regions, final DecodeOptions options) {
        final long started = System.nanoTime();
        return decodeRegionsGray(data, width, height, stride, regions,
                options, started, false);
    }

    synchronized DecodingResult decodeRegionsGray(final ByteBuffer data, final int width,
            final int height, final int stride, final List<Region> regions,
            final DecodeOptions options, final long started,
            final boolean allowArray) {
        final long current = requireOpen();
        if (options == null) throw new IllegalArgumentException("decoding options required");
        FacadeSupport.validateBuffer(data, width, height, stride, allowArray);
        final boolean direct = data.isDirect();
        return decode(current, direct ? data : data.array(), direct,
                direct ? data.position() : data.arrayOffset() + data.position(), data.remaining(),
                width, height, stride, regions, options, started);
    }

    /**
     * Returns negotiated formats, including after close.
     * @return immutable twelve-family capability set
     */
    public Set<Symbology> getSupportedSymbologies() { return FacadeSupport.supported(supportedMask); }

    /**
     * Returns allocation/latest-operation participation without resetting metrics or scanning.
     * @return independent immutable execution snapshot
     * @throws IllegalStateException if closed or native execution facts are invalid
     */
    public synchronized ExecutionInfo getExecutionInfo() {
        return FacadeSupport.executionInfo(NativeBridge.executionInfo(requireOpen()));
    }

    long requireOpen() {
        if (!handle.isPresent()) throw new IllegalStateException("region decoder is closed");
        return handle.getAsLong();
    }

    /**
     * Serializes with active calls, drains work and unregisters this owner.
     *
     * <p>Other owners and returned results remain valid. The last owner retires the shared pool.
     * Repeated close is harmless and does not retry failed destruction. No finalizer frees it.
     *
     * @throws IllegalStateException if native destruction or worker joining fails
     */
    @Override public synchronized void close() {
        final OptionalLong current = handle;
        handle = OptionalLong.empty();
        if (current.isPresent()) NativeBridge.close(current.getAsLong());
    }
}
