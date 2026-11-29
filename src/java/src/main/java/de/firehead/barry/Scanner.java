// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry;

import de.firehead.barry.symbologies.Symbology;
import java.nio.ByteBuffer;
import java.util.OptionalLong;
import java.util.Set;
import de.firehead.barry.input.ExecutionOptions;
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.input.LocalizationOptions;
import de.firehead.barry.internal.NativeBridge;
import de.firehead.barry.internal.NativeResultAssembly;
import de.firehead.barry.internal.SelectionWords;
import de.firehead.barry.output.DecodingResult;
import de.firehead.barry.output.LocalizationResult;
import de.firehead.barry.output.ExecutionInfo;

/**
 * Synchronous native scanner with serialized operations and explicit resource ownership.
 *
 * <p>Borrowed unsigned grayscale has dimensions {@code 1..65535}, at most 100,000,000 pixels,
 * stride at least width and storage {@code (height - 1) * stride + width} bytes. Final-row
 * padding is optional. Direct buffers use position/remaining unchanged. Keep pixels and buffer
 * state unchanged until return; results own their data after reuse/close. For an array window,
 * add its pixel origin (not its byte offset) to map local geometry back to the parent image.
 *
 * <p>Calls and close share this owner's monitor. The original-entry clock includes validation,
 * monitor wait and result finalization; an absent budget is unlimited. Invalid arguments leave the
 * owner reusable; other processing failures close it. Independent owners may run concurrently.
 * Close explicitly: no finalizer frees resources. Subclasses must preserve this monitor, the
 * original-entry clock and borrowed-input lifetime.
 */
public class Scanner implements AutoCloseable {
    private static final ScanOptions DEFAULT_SCAN = ScanOptions.defaults();
    private static final LocalizationOptions DEFAULT_LOCALIZATION = LocalizationOptions.defaults();
    private final int supportedMask;
    private OptionalLong handle;

    /**
     * Initializes reusable native resources with automatic execution allocation outside budgets.
     *
     * @throws UnsatisfiedLinkError if native loading or capabilities are incompatible
     * @throws IllegalStateException if result assembly or worker initialization fails
     */
    public Scanner() { this(ExecutionOptions.defaults()); }

    /**
     * Initializes reusable native localization and decoder resources outside operation budgets.
     *
     * @param options nonnull caller-inclusive execution allocation
     * @throws IllegalArgumentException if options is null
     * @throws UnsatisfiedLinkError if native loading or capabilities are incompatible
     * @throws IllegalStateException if result assembly or worker initialization fails
     */
    public Scanner(final ExecutionOptions options) {
        if (options == null) throw new IllegalArgumentException("execution options required");
        SelectionWords.initialize();
        NativeResultAssembly.initialize();
        NativeLibrary.load();
        supportedMask = NativeBridge.supportedSymbologyMask();
        FacadeSupport.supported(supportedMask);
        final long created = NativeBridge.create(true, options.getMaxParticipants().orElse(0));
        if (created == 0) throw new IllegalStateException("unable to initialize decoding workers");
        handle = OptionalLong.of(created);
    }

    /**
     * Localizes and decodes barcodes in borrowed grayscale without a timeout.
     *
     * @param data array borrowed from index zero
     * @param width image width in pixels, {@code 1..65535}
     * @param height image height in pixels, {@code 1..65535}
     * @param stride bytes per row, at least width
     * @return independent immutable complete or partial decoded barcodes
     * @throws IllegalArgumentException if image storage, dimensions or options are invalid
     * @throws IllegalStateException if closed or native processing fails
     */
    public DecodingResult scanGray(final byte[] data, final int width, final int height, final int stride) {
        final long started = System.nanoTime();
        return scanGray(data, 0, width, height, stride, DEFAULT_SCAN, started);
    }

    /**
     * Localizes and decodes barcodes in borrowed grayscale with explicit options.
     *
     * @param data array borrowed from index zero
     * @param width image width in pixels, {@code 1..65535}
     * @param height image height in pixels, {@code 1..65535}
     * @param stride bytes per row, at least width
     * @param options nonnull budget, format selection and region limit
     * @return independent immutable complete or partial decoded barcodes
     * @throws IllegalArgumentException if image storage, dimensions or options are invalid
     * @throws IllegalStateException if closed or native processing fails
     */
    public DecodingResult scanGray(final byte[] data, final int width, final int height, final int stride,
            final ScanOptions options) {
        final long started = System.nanoTime();
        return scanGray(data, 0, width, height, stride, options, started);
    }

    /**
     * Localizes and decodes barcodes in borrowed grayscale without a timeout.
     *
     * @param data borrowed backing array
     * @param offset index of the first submitted pixel; corners are relative to this window
     * @param width image width in pixels, {@code 1..65535}
     * @param height image height in pixels, {@code 1..65535}
     * @param stride bytes per row, at least width
     * @return independent immutable complete or partial decoded barcodes
     * @throws IllegalArgumentException if image storage, dimensions or options are invalid
     * @throws IllegalStateException if closed or native processing fails
     */
    public DecodingResult scanGray(final byte[] data, final int offset, final int width, final int height, final int stride) {
        final long started = System.nanoTime();
        return scanGray(data, offset, width, height, stride, DEFAULT_SCAN, started);
    }

    /**
     * Localizes and decodes barcodes in borrowed grayscale with explicit options.
     *
     * @param data borrowed backing array
     * @param offset index of the first submitted pixel; corners are relative to this window
     * @param width image width in pixels, {@code 1..65535}
     * @param height image height in pixels, {@code 1..65535}
     * @param stride bytes per row, at least width
     * @param options nonnull budget, format selection and region limit
     * @return independent immutable complete or partial decoded barcodes
     * @throws IllegalArgumentException if image storage, dimensions or options are invalid
     * @throws IllegalStateException if closed or native processing fails
     */
    public DecodingResult scanGray(final byte[] data, final int offset, final int width, final int height, final int stride,
            final ScanOptions options) {
        final long started = System.nanoTime();
        return scanGray(data, offset, width, height, stride, options, started);
    }

    final synchronized DecodingResult scanGray(final byte[] data, final int offset, final int width,
            final int height, final int stride, final ScanOptions options, final long started) {
        final long current = requireOpen();
        if (options == null) throw new IllegalArgumentException("invalid decoding options");
        final int length = FacadeSupport.validateArray(data, offset, width, height, stride);
        return scan(current, data, false, offset, length, width, height, stride, options, started);
    }

    private DecodingResult scan(final long current, final Object data, final boolean direct,
            final int offset, final int length, final int width, final int height, final int stride,
            final ScanOptions options, final long started) {
        try {
            final SelectionWords selection = FacadeSupport.selection(options.getSymbologies());
            final NativeResultAssembly output = NativeResultAssembly.create(selection);
            NativeBridge.process(current, data, direct, offset, length, width, height, stride,
                    0, options.getBudgetMs().orElse(0L),
                    FacadeSupport.resolveMask(selection.enabledMask, supportedMask),
                    selection.eanUpcSubtypes, selection.supplementPolicy,
                    selection.itfSubtypes, selection.itfMinLength, selection.itfMaxLength,
                    selection.qrSubtypes, selection.pdf417Subtypes, selection.dataBarSubtypes,
                    selection.dataBarReadLinkedComponent,
                    options.getMaxRegions(), null, 0, started, output);
            return output.decoding(started, options.getBudgetMs());
        } catch (final IllegalArgumentException failure) {
            throw failure;
        } catch (final RuntimeException | Error failure) {
            invalidate(failure);
            throw failure;
        }
    }

    /**
     * Localizes and decodes barcodes in borrowed grayscale without a timeout.
     *
     * @param data direct buffer borrowed at its current position
     * @param width image width in pixels, {@code 1..65535}
     * @param height image height in pixels, {@code 1..65535}
     * @param stride bytes per row, at least width
     * @return independent immutable complete or partial decoded barcodes
     * @throws IllegalArgumentException if image storage, dimensions or options are invalid
     * @throws IllegalStateException if closed or native processing fails
     */
    public DecodingResult scanGray(final ByteBuffer data, final int width, final int height, final int stride) {
        final long started = System.nanoTime();
        return scanGray(data, width, height, stride, DEFAULT_SCAN, started, false);
    }

    /**
     * Localizes and decodes barcodes in borrowed grayscale with explicit options.
     *
     * @param data direct buffer borrowed at its current position
     * @param width image width in pixels, {@code 1..65535}
     * @param height image height in pixels, {@code 1..65535}
     * @param stride bytes per row, at least width
     * @param options nonnull budget, format selection and region limit
     * @return independent immutable complete or partial decoded barcodes
     * @throws IllegalArgumentException if image storage, dimensions or options are invalid
     * @throws IllegalStateException if closed or native processing fails
     */
    public DecodingResult scanGray(final ByteBuffer data, final int width, final int height, final int stride,
            final ScanOptions options) {
        final long started = System.nanoTime();
        return scanGray(data, width, height, stride, options, started, false);
    }

    final synchronized DecodingResult scanGray(final ByteBuffer data, final int width,
            final int height, final int stride, final ScanOptions options, final long started,
            final boolean allowArray) {
        final long current = requireOpen();
        if (options == null) throw new IllegalArgumentException("invalid decoding options");
        FacadeSupport.validateBuffer(data, width, height, stride, allowArray);
        final boolean direct = data.isDirect();
        return scan(current, direct ? data : data.array(), direct,
                direct ? data.position() : data.arrayOffset() + data.position(), data.remaining(),
                width, height, stride, options, started);
    }

    /**
     * Locates barcode bodies without decoding in borrowed grayscale without a timeout.
     *
     * @param data array borrowed from index zero
     * @param width image width in pixels, {@code 1..65535}
     * @param height image height in pixels, {@code 1..65535}
     * @param stride bytes per row, at least width
     * @return independent immutable complete or partial geometry-only regions
     * @throws IllegalArgumentException if image storage, dimensions or options are invalid
     * @throws IllegalStateException if closed or native processing fails
     */
    public LocalizationResult findRegionsGray(final byte[] data, final int width, final int height, final int stride) {
        final long started = System.nanoTime();
        return findRegionsGray(data, 0, width, height, stride, DEFAULT_LOCALIZATION, started);
    }

    /**
     * Locates barcode bodies without decoding in borrowed grayscale with explicit options.
     *
     * @param data array borrowed from index zero
     * @param width image width in pixels, {@code 1..65535}
     * @param height image height in pixels, {@code 1..65535}
     * @param stride bytes per row, at least width
     * @param options nonnull budget, format selection and region limit
     * @return independent immutable complete or partial geometry-only regions
     * @throws IllegalArgumentException if image storage, dimensions or options are invalid
     * @throws IllegalStateException if closed or native processing fails
     */
    public LocalizationResult findRegionsGray(final byte[] data, final int width, final int height, final int stride,
            final LocalizationOptions options) {
        final long started = System.nanoTime();
        return findRegionsGray(data, 0, width, height, stride, options, started);
    }

    /**
     * Locates barcode bodies without decoding in borrowed grayscale without a timeout.
     *
     * @param data borrowed backing array
     * @param offset index of the first submitted pixel; corners are relative to this window
     * @param width image width in pixels, {@code 1..65535}
     * @param height image height in pixels, {@code 1..65535}
     * @param stride bytes per row, at least width
     * @return independent immutable complete or partial geometry-only regions
     * @throws IllegalArgumentException if image storage, dimensions or options are invalid
     * @throws IllegalStateException if closed or native processing fails
     */
    public LocalizationResult findRegionsGray(final byte[] data, final int offset, final int width, final int height, final int stride) {
        final long started = System.nanoTime();
        return findRegionsGray(data, offset, width, height, stride, DEFAULT_LOCALIZATION, started);
    }

    /**
     * Locates barcode bodies without decoding in borrowed grayscale with explicit options.
     *
     * @param data borrowed backing array
     * @param offset index of the first submitted pixel; corners are relative to this window
     * @param width image width in pixels, {@code 1..65535}
     * @param height image height in pixels, {@code 1..65535}
     * @param stride bytes per row, at least width
     * @param options nonnull budget, format selection and region limit
     * @return independent immutable complete or partial geometry-only regions
     * @throws IllegalArgumentException if image storage, dimensions or options are invalid
     * @throws IllegalStateException if closed or native processing fails
     */
    public LocalizationResult findRegionsGray(final byte[] data, final int offset, final int width, final int height, final int stride,
            final LocalizationOptions options) {
        final long started = System.nanoTime();
        return findRegionsGray(data, offset, width, height, stride, options, started);
    }

    final synchronized LocalizationResult findRegionsGray(final byte[] data, final int offset, final int width,
            final int height, final int stride, final LocalizationOptions options, final long started) {
        final long current = requireOpen();
        if (options == null) throw new IllegalArgumentException("invalid localization options");
        final int length = FacadeSupport.validateArray(data, offset, width, height, stride);
        return localize(current, data, false, offset, length, width, height, stride, options, started);
    }

    private LocalizationResult localize(final long current, final Object data, final boolean direct,
            final int offset, final int length, final int width, final int height, final int stride,
            final LocalizationOptions options, final long started) {
        try {
            final SelectionWords selection = FacadeSupport.selection(options.getSymbologies());
            final NativeResultAssembly output = NativeResultAssembly.create(selection);
            NativeBridge.process(current, data, direct, offset, length, width, height, stride,
                    1, options.getBudgetMs().orElse(0L),
                    FacadeSupport.resolveMask(selection.enabledMask, supportedMask),
                    selection.eanUpcSubtypes, selection.supplementPolicy,
                    selection.itfSubtypes, selection.itfMinLength, selection.itfMaxLength,
                    selection.qrSubtypes, selection.pdf417Subtypes, selection.dataBarSubtypes,
                    selection.dataBarReadLinkedComponent,
                    options.getMaxRegions(), null, 0, started, output);
            return output.localization(started, options.getBudgetMs());
        } catch (final IllegalArgumentException failure) {
            throw failure;
        } catch (final RuntimeException | Error failure) {
            invalidate(failure);
            throw failure;
        }
    }

    /**
     * Locates barcode bodies without decoding in borrowed grayscale without a timeout.
     *
     * @param data direct buffer borrowed at its current position
     * @param width image width in pixels, {@code 1..65535}
     * @param height image height in pixels, {@code 1..65535}
     * @param stride bytes per row, at least width
     * @return independent immutable complete or partial geometry-only regions
     * @throws IllegalArgumentException if image storage, dimensions or options are invalid
     * @throws IllegalStateException if closed or native processing fails
     */
    public LocalizationResult findRegionsGray(final ByteBuffer data, final int width, final int height, final int stride) {
        final long started = System.nanoTime();
        return findRegionsGray(data, width, height, stride, DEFAULT_LOCALIZATION, started, false);
    }

    /**
     * Locates barcode bodies without decoding in borrowed grayscale with explicit options.
     *
     * @param data direct buffer borrowed at its current position
     * @param width image width in pixels, {@code 1..65535}
     * @param height image height in pixels, {@code 1..65535}
     * @param stride bytes per row, at least width
     * @param options nonnull budget, format selection and region limit
     * @return independent immutable complete or partial geometry-only regions
     * @throws IllegalArgumentException if image storage, dimensions or options are invalid
     * @throws IllegalStateException if closed or native processing fails
     */
    public LocalizationResult findRegionsGray(final ByteBuffer data, final int width, final int height, final int stride,
            final LocalizationOptions options) {
        final long started = System.nanoTime();
        return findRegionsGray(data, width, height, stride, options, started, false);
    }

    final synchronized LocalizationResult findRegionsGray(final ByteBuffer data, final int width,
            final int height, final int stride, final LocalizationOptions options, final long started,
            final boolean allowArray) {
        final long current = requireOpen();
        if (options == null) throw new IllegalArgumentException("invalid localization options");
        FacadeSupport.validateBuffer(data, width, height, stride, allowArray);
        final boolean direct = data.isDirect();
        return localize(current, direct ? data : data.array(), direct,
                direct ? data.position() : data.arrayOffset() + data.position(), data.remaining(),
                width, height, stride, options, started);
    }

    /**
     * Returns negotiated formats, including after close.
     * @return immutable set of supported families
     */
    public Set<Symbology> getSupportedSymbologies() { return FacadeSupport.supported(supportedMask); }

    /**
     * Returns allocation/latest-operation participation without resetting metrics or scanning.
     * @return independent immutable execution snapshot
     * @throws IllegalStateException if the owner is closed or native facts are invalid
     */
    public synchronized ExecutionInfo getExecutionInfo() {
        return FacadeSupport.executionInfo(NativeBridge.executionInfo(requireOpen()));
    }

    final long requireOpen() {
        if (!handle.isPresent()) throw new IllegalStateException("scanner is closed");
        return handle.getAsLong();
    }

    private void invalidate(final Throwable primary) {
        try { close(); } catch (final RuntimeException | Error failure) {
            if (primary != failure) primary.addSuppressed(failure);
        }
    }

    /**
     * Drains work and unregisters this owner, serialized with all active calls.
     *
     * <p>Repeated close is harmless; other owners and returned results remain valid. The last
     * owner retires the shared helper pool. Failed destruction is not retried by repeated close.
     *
     * @throws IllegalStateException if native destruction or worker joining fails
     */
    @Override public synchronized void close() {
        final OptionalLong current = handle;
        handle = OptionalLong.empty();
        if (current.isPresent()) NativeBridge.close(current.getAsLong());
    }
}
