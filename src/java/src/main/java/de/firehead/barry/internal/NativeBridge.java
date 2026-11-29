// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT
package de.firehead.barry.internal;

/**
 * Provides the unsupported, versioned JNI transport used by the public owners.
 *
 * <p>{@link de.firehead.barry.NativeLibrary} exclusively owns loading and ABI16/JNI12/options6
 * negotiation. Callers serialize processing and shutdown for each live handle. Callbacks run
 * synchronously; borrowed pixels remain valid until return and never escape through a result.
 */
public final class NativeBridge {
    private NativeBridge() { }

    /**
     * Returns the loaded core ABI version.
     *
     * @return native core ABI version, required to be {@code 16}
     */
    public static native int abiVersion();

    /**
     * Returns the loaded JNI transport version.
     *
     * @return JNI transport version, required to be {@code 12}
     */
    public static native int bridgeVersion();

    /**
     * Returns the loaded native options contract version.
     *
     * @return native options contract version, required to be {@code 6}
     */
    public static native int optionsContractVersion();

    /**
     * Returns the native format capability mask.
     *
     * @return native family bits indexed by {@link de.firehead.barry.symbologies.Symbology#getId()} minus one
     */
    public static native int supportedSymbologyMask();

    /**
     * Creates a native handle with scanner or supplied-region resources; close it explicitly.
     *
     * @param scanner whether whole-frame localization resources are required
     * @param maxParticipants nonnegative caller-inclusive limit; zero selects the default
     * @return native handle, or zero on initialization failure
     * @throws IllegalArgumentException if a positive limit exceeds the available CPUs
     */
    public static native long create(final boolean scanner, final int maxParticipants);

    /**
     * Returns a copied execution snapshot while the caller holds the owner monitor.
     *
     * @param handle live native handle
     * @return available CPUs, participant limit, pool helpers, used participants and peak count
     * @throws IllegalStateException if the handle is closed or poisoned
     */
    public static native int[] executionInfo(final long handle);

    /**
     * Drains workers and releases a handle while serialized with processing.
     *
     * @param handle handle to release; repeated close of a stale handle is harmless
     */
    public static native void close(final long handle);

    /**
     * Processes borrowed grayscale pixels using the original public-entry clock.
     *
     * <p>The sink is confined to this call. Pixel storage and supplied geometry remain borrowed
     * until return. The original timestamp precedes Java validation and monitor acquisition.
     *
     * @param handle live, caller-serialized native handle
     * @param pixels byte array or direct byte buffer selected by {@code direct}
     * @param direct whether {@code pixels} is a direct byte buffer
     * @param offset first accessible byte index
     * @param length accessible byte count starting at {@code offset}
     * @param width image width in pixels
     * @param height image height in pixels
     * @param stride image row stride in bytes
     * @param operation zero for scan, one for localization, two for supplied regions
     * @param budgetMs nonnegative original-entry budget in milliseconds; zero is unlimited
     * @param symbologyMask requested native capability bits
     * @param eanUpcSubtypes exact EAN/UPC subtype bits, even when the family is not enabled
     * @param supplementPolicy EAN/UPC attachment policy ID, validated for all operations
     * @param itfSubtypes exact ITF subtype bits, even when the family is not enabled
     * @param itfMinLength inclusive nonnegative minimum decoded ITF length
     * @param itfMaxLength inclusive nonnegative maximum decoded ITF length, or -1 for unbounded
     * @param qrSubtypes exact QR subtype bits, even when the family is not enabled
     * @param pdf417Subtypes exact PDF417 subtype bits, even when the family is not enabled
     * @param dataBarSubtypes exact DataBar subtype bits, even when the family is not enabled
     * @param dataBarReadLinkedComponent 1 to read linked components or 0 for primary only
     * @param maxRegions region limit in {@code 1..128}
     * @param corners eight interleaved coordinates per supplied region
     * @param regionCount supplied-region count in {@code 0..128}
     * @param originalEntry original {@link System#nanoTime()} timestamp
     * @param output synchronous sink for independent result storage
     * @throws IllegalArgumentException if an image window, request or geometry is invalid
     * @throws IllegalStateException if the owner is closed, poisoned or conversion fails
     */
    public static native void process(final long handle, final Object pixels, final boolean direct,
            final int offset, final int length, final int width, final int height, final int stride,
            final int operation, final long budgetMs, final int symbologyMask,
            final int eanUpcSubtypes, final int supplementPolicy, final int itfSubtypes,
            final int itfMinLength, final int itfMaxLength, final int qrSubtypes,
            final int pdf417Subtypes, final int dataBarSubtypes,
            final int dataBarReadLinkedComponent, final int maxRegions,
            final double[] corners, final int regionCount, final long originalEntry,
            final ResultSink output);

    /**
     * Receives counted UTF-16 strings and copied Java arrays after ABI/JNI negotiation.
     *
     * <p>No borrowed pixels or mutable native state escape. Transport packets remain internal;
     * the public details classes expose their validated interpretation.
     */
    public interface ResultSink {
        /**
         * Receives a decoded record, including exact bytes where exposed.
         *
         * @param text counted UTF-16 text, empty when unavailable
         * @param symbology exact native enum name
         * @param left clipped left pixel-edge bound
         * @param top clipped top pixel-edge bound
         * @param right clipped exclusive right bound
         * @param bottom clipped exclusive bottom bound
         * @param corners eight copied clockwise coordinates starting topmost, then leftmost
         * @param votes agreeing primary samples for linear and DataBar; one otherwise
         * @param scanlines tested primary samples for linear and DataBar; zero otherwise
         * @param fitError common finite nonnegative geometry-fit error
         * @param qr copied ten-int QR metadata packet with the physical subtype ID last,
         *     empty when absent
         * @param dm copied Data Matrix metadata packet, empty when absent
         * @param payload copied Data Matrix, PDF, Aztec, MaxiCode, DotCode or Han Xin bytes,
         *     empty otherwise
         * @param pdf null or thirteen-int PDF header, then ECI triples and Macro raw words
         * @param macroFileId Macro file identity, null when Macro metadata is absent
         * @param aztec null or an eleven-word Aztec header: text, compact, layers, data words,
         *     payload corrections, mode corrections, ECI count, GS1, reader init, append index,
         *     append count; followed by ordered ECI offset/assignment pairs
         * @param sequenceId Aztec append identifier, empty for Aztec when absent, null otherwise
         * @param maxicode null or seven-word MaxiCode header: text, mode, primary and secondary
         *     corrections, append index and count, ECI count; then ordered ECI offset/assignment pairs
         * @param postalCode encoded MaxiCode postal code, nonnull in modes 2/3 only
         * @param countryCode encoded MaxiCode country code, nonnull in modes 2/3 only
         * @param serviceClass encoded MaxiCode service class, nonnull in modes 2/3 only
         * @param dataBar null or a five-word DataBar header: layout, data rows, linkage, primary
         *     length, secondary offset (zero when absent); then ordered identifier/offset/length
         *     triples for each additional packet
         * @param dataBarBytes packed additional DataBar packet bytes, null for other formats
         * @param dotcode null or an eleven-word DotCode header: text, rows, columns, mask,
         *     corrections, GS1, reader programming, two ASCII macro digits (both zero if absent),
         *     one-based append index and count (both zero if absent); then ordered ECI pairs
         * @param hanXin null or a six-word Han Xin header: text, version, level, mask,
         *     payload corrections, GS1; then ordered ECI offset/assignment pairs
         * @param eanUpcSubtype retail subtype ID, zero for other formats
         * @param eanUpcSupplementLength counted retail suffix digits, zero when absent
         * @param itfSubtype physical ITF subtype ID, zero for other formats
         */
        void barcode(final String text, final String symbology, final int left, final int top,
                final int right, final int bottom, final double[] corners, final int votes,
                final int scanlines, final double fitError, final int[] qr, final int[] dm,
                final byte[] payload, final int[] pdf, final String macroFileId,
                final int[] aztec, final byte[] sequenceId, final int[] maxicode,
                final String postalCode, final String countryCode, final String serviceClass,
                final int[] dataBar, final byte[] dataBarBytes, final int[] dotcode,
                final int[] hanXin,
                final int eanUpcSubtype, final int eanUpcSupplementLength, final int itfSubtype);

        /**
         * Receives copied localization geometry in original image coordinates.
         *
         * @param left clipped left pixel-edge bound
         * @param top clipped top pixel-edge bound
         * @param right clipped exclusive right bound
         * @param bottom clipped exclusive bottom bound
         * @param corners eight clockwise coordinates starting topmost, then leftmost
         */
        void region(final int left, final int top, final int right, final int bottom,
                final double[] corners);

        /**
         * Finalizes once after all record callbacks; completion is not a recall guarantee.
         *
         * @param complete whether configured native passes completed
         * @param stop zero complete, one deadline, two region limit, three work limit
         * @param localizationMs union of active localization intervals in milliseconds, not summed
         *     worker time or original-entry elapsed time; zero for supplied regions
         * @param availableCpus available CPU count
         * @param participantLimit caller-inclusive participant limit
         * @param poolHelpers initialized helper count
         * @param participantsUsed caller-inclusive participants used
         * @param peakParticipants peak active participant count
         */
        void finish(final boolean complete, final int stop, final double localizationMs,
                final int availableCpus, final int participantLimit, final int poolHelpers,
                final int participantsUsed, final int peakParticipants);
    }
}
