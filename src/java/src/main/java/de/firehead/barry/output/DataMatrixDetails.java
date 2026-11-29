// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.output;

import java.util.Objects;
import java.util.OptionalInt;

/**
 * Immutable exact ECC200 bytes and interpretation metadata, independent of native scratch.
 *
 * <p>Supported square sides are 10, 12, 14, 16, 18, 20, 22, 24, 26, 32, 36, 40, 44, 48, 52, 64,
 * 72, 80, 88, 96, 104, 120, 132 and 144. Rectangles are 8x18, 8x32, 12x26, 12x36, 16x36 or 16x48.
 *
 * <p>Scanner text without ECI is available only for ASCII payloads. Recognized ECI assignments are
 * 0..35 except 14/19, plus 170. Unsupported assignments preserve bytes but make text unavailable;
 * malformed declared text can reject a candidate. Building metadata does not decode payload bytes.
 */
public final class DataMatrixDetails implements ExactPayloadDetails {
    private static final int[] SQUARES = {
        10, 12, 14, 16, 18, 20, 22, 24, 26, 32, 36, 40, 44, 48, 52, 64,
        72, 80, 88, 96, 104, 120, 132, 144
    };
    private final byte[] payloadBytes;
    private final boolean textAvailable;
    private final int rows;
    private final int columns;
    private final OptionalInt eci;
    private final boolean gs1;
    private final int correctedCodewords;
    private final OptionalInt macro;
    private final OptionalInt sequenceIndex;
    private final OptionalInt sequenceCount;
    private final OptionalInt sequenceFileId;
    private final boolean readerProgramming;
    private final OptionalInt fnc1Position;
    private final OptionalInt applicationIndicator;

    /** Validates the native packet and projects exactly its canonical absence encodings. */
    private DataMatrixDetails(final byte[] payload, final int[] wire) {
        this(payload, wireTextAvailable(payload, wire), wire[1], wire[2],
                OutputSupport.optionalInt(wire[3], -1), wire[4] != 0, wire[5],
                OutputSupport.optionalInt(wire[6], 0), OutputSupport.optionalInt(wire[7], -1),
                OutputSupport.optionalInt(wire[8], 0), OutputSupport.optionalInt(wire[9], -1),
                wire[10] != 0, OutputSupport.optionalInt(wire[11], 0),
                OutputSupport.optionalInt(wire[12], -1));
    }

    private static boolean wireTextAvailable(final byte[] payload, final int[] wire) {
        if (wire.length != 14 || wire[13] != payload.length
                || !isFlag(wire[0]) || !isFlag(wire[4]) || !isFlag(wire[10])) {
            throw new IllegalStateException("invalid native Data Matrix metadata");
        }
        return wire[0] != 0;
    }

    private static boolean isFlag(final int value) {
        return value == 0 || value == 1;
    }

    /**
     * Validates ECC200 metadata and snapshots exact bytes for builders and native assembly.
     * @param payloadBytes nonnull exact bytes, at most 4096
     * @param textAvailable whether supported text is available
     * @param rows supported ECC200 module row count
     * @param columns supported ECC200 module column count
     * @param eci optional assignment, 0..999999
     * @param gs1 first-position FNC1 flag
     * @param correctedCodewords corrected count, 0..2178
     * @param macro optional Macro header, 5 or 6
     * @param sequenceIndex optional zero-based append index
     * @param sequenceCount optional append count, 2..16
     * @param sequenceFileId optional append file ID, 1..64516
     * @param readerProgramming reader-programming header flag
     * @param fnc1Position optional FNC1 position, 1 GS1 or 2 second
     * @param applicationIndicator optional indicator, required for second-position FNC1 only
     * @throws IllegalArgumentException if payload or metadata is invalid
     * @throws NullPointerException if any optional wrapper is null
     */
    private DataMatrixDetails(final byte[] payloadBytes, final boolean textAvailable, final int rows,
            final int columns, final OptionalInt eci, final boolean gs1,
            final int correctedCodewords, final OptionalInt macro,
            final OptionalInt sequenceIndex, final OptionalInt sequenceCount,
            final OptionalInt sequenceFileId, final boolean readerProgramming,
            final OptionalInt fnc1Position, final OptionalInt applicationIndicator) {
        Objects.requireNonNull(eci);
        Objects.requireNonNull(macro);
        Objects.requireNonNull(sequenceFileId);
        Objects.requireNonNull(fnc1Position);
        Objects.requireNonNull(applicationIndicator);
        final boolean appendValid = OutputSupport.validAppend(sequenceIndex, sequenceCount, 2, 16);
        final boolean firstPosition = fnc1Position.isPresent() && fnc1Position.getAsInt() == 1;
        final boolean secondPosition = fnc1Position.isPresent() && fnc1Position.getAsInt() == 2;
        boolean size = false;
        for (final int square : SQUARES) size |= rows == square && columns == square;
        size |= rows == 8 && (columns == 18 || columns == 32)
            || rows == 12 && (columns == 26 || columns == 36)
            || rows == 16 && (columns == 36 || columns == 48);
        if (payloadBytes == null || payloadBytes.length > 4096 || !size || !appendValid
                || sequenceCount.isPresent() != sequenceFileId.isPresent()
                || (sequenceFileId.isPresent()
                    && (sequenceFileId.getAsInt() < 1 || sequenceFileId.getAsInt() > 64516))
                || (eci.isPresent() && (eci.getAsInt() < 0 || eci.getAsInt() > 999999))
                || correctedCodewords < 0 || correctedCodewords > 2178
                || (macro.isPresent() && macro.getAsInt() != 5 && macro.getAsInt() != 6)
                || (fnc1Position.isPresent() && !firstPosition && !secondPosition)
                || gs1 != firstPosition || secondPosition != applicationIndicator.isPresent()
                || (secondPosition && !validIndicator(applicationIndicator.getAsInt())))
            throw new IllegalArgumentException("invalid Data Matrix metadata");
        this.payloadBytes = payloadBytes.clone();
        this.textAvailable = textAvailable;
        this.rows = rows;
        this.columns = columns;
        this.eci = eci;
        this.gs1 = gs1;
        this.correctedCodewords = correctedCodewords;
        this.macro = macro;
        this.sequenceIndex = sequenceIndex;
        this.sequenceCount = sequenceCount;
        this.sequenceFileId = sequenceFileId;
        this.readerProgramming = readerProgramming;
        this.fnc1Position = fnc1Position;
        this.applicationIndicator = applicationIndicator;
    }

    private static boolean validIndicator(final int value) {
        return value >= 66 && value <= 91 || value >= 98 && value <= 123
                || value >= 130 && value <= 229;
    }

    /**
     * Returns the nonnull exact payload, 0..4096 bytes; defensively copied.
     * @return the nonnull exact payload, 0..4096 bytes; defensively copied
     */
    @Override
    public byte[] getPayloadBytes() { return payloadBytes.clone(); }

    /** {@inheritDoc} */
    @Override
    public boolean isTextAvailable() { return textAvailable; }

    /**
     * Returns the ECC200 module rows in a supported square or rectangular layout.
     * @return the ECC200 module rows in a supported square or rectangular layout
     */
    public int getRows() { return rows; }

    /**
     * Returns the ECC200 module columns in a supported square or rectangular layout.
     * @return the ECC200 module columns in a supported square or rectangular layout
     */
    public int getColumns() { return columns; }

    /**
     * Returns the ECI assignment, 0..999999.
     * @return the ECI assignment, or empty when absent
     */
    public OptionalInt getEci() { return eci; }

    /**
     * Returns whether first-position FNC1 marks GS1.
     * @return whether first-position FNC1 marks GS1
     */
    public boolean isGs1() { return gs1; }

    /**
     * Returns the corrected-codeword count, 0..2178; not confidence.
     * @return the corrected-codeword count, 0..2178; not confidence
     */
    public int getCorrectedCodewords() { return correctedCodewords; }

    /**
     * Returns the Macro header, 5 or 6.
     * @return the Macro header, or empty when absent
     */
    public OptionalInt getMacro() { return macro; }

    /**
     * Returns the zero-based append index below the count.
     * @return the append index, or empty without structured append
     */
    public OptionalInt getSequenceIndex() { return sequenceIndex; }

    /**
     * Returns the append count, 2..16.
     * @return the append count, or empty without structured append
     */
    public OptionalInt getSequenceCount() { return sequenceCount; }

    /**
     * Returns the append file ID, 1..64516.
     * @return the append file ID, or empty without structured append
     */
    public OptionalInt getSequenceFileId() { return sequenceFileId; }

    /**
     * Returns whether the reader-programming header is present.
     * @return whether the reader-programming header is present
     */
    public boolean isReaderProgramming() { return readerProgramming; }

    /**
     * Returns the FNC1 position: 1 GS1 or 2 second.
     * @return the FNC1 position, or empty when absent
     */
    public OptionalInt getFnc1Position() { return fnc1Position; }

    /**
     * Returns the second-position indicator, 66..91, 98..123 or 130..229.
     * @return the indicator, or empty without second-position FNC1
     */
    public OptionalInt getApplicationIndicator() { return applicationIndicator; }

    /**
     * Creates a reusable builder seeded with exact payload and module dimensions.
     *
     * <p>{@code textAvailable}, {@code gs1} and {@code readerProgramming} default to false;
     * {@code correctedCodewords} defaults to zero and optional headers default to empty.
     * All properties remain configurable.
     * The append index, count and file ID must be supplied together. The GS1 flag must agree
     * with first-position FNC1, and second-position FNC1 requires an application indicator.
     *
     * <p>Setters retain arguments; each build validates and snapshots payload bytes once.
     * Reusing the builder or its inputs cannot change an earlier value.
     * @param payloadBytes the nonnull exact payload, 0..4096 bytes
     * @param rows the ECC200 module rows in a supported square or rectangular layout
     * @param columns the ECC200 module columns in a supported square or rectangular layout
     * @return a new builder
     */
    public static Builder builder(final byte[] payloadBytes, final int rows, final int columns) {
        return new Builder(payloadBytes, rows, columns);
    }

    /**
     * Mutable, call-confined construction state. Validation and defensive snapshots occur in
     * {@link #build()}.
     */
    public static final class Builder {
        static DataMatrixDetails fromNative(final byte[] payload, final int[] wire) {
            return new DataMatrixDetails(payload, wire);
        }


        private byte[] payloadBytes;
        private boolean textAvailable = false;
        private int rows;
        private int columns;
        private OptionalInt eci = OptionalInt.empty();
        private boolean gs1 = false;
        private int correctedCodewords = 0;
        private OptionalInt macro = OptionalInt.empty();
        private OptionalInt sequenceIndex = OptionalInt.empty();
        private OptionalInt sequenceCount = OptionalInt.empty();
        private OptionalInt sequenceFileId = OptionalInt.empty();
        private boolean readerProgramming = false;
        private OptionalInt fnc1Position = OptionalInt.empty();
        private OptionalInt applicationIndicator = OptionalInt.empty();

        private Builder(final byte[] payloadBytes, final int rows, final int columns) {
            this.payloadBytes = payloadBytes;
            this.rows = rows;
            this.columns = columns;
        }

        /**
         * Stores the nonnull exact payload, 0..4096 bytes; validation occurs on build.
         * @param payloadBytes the nonnull exact payload, 0..4096 bytes
         * @return this builder
         */
        public Builder payloadBytes(final byte[] payloadBytes) { this.payloadBytes = payloadBytes; return this; }

        /**
         * Stores whether a supported text interpretation is available, including empty text;
         * validation occurs on build.
         * @param textAvailable whether a supported text interpretation is available, including
         *     empty text
         * @return this builder
         */
        public Builder textAvailable(final boolean textAvailable) { this.textAvailable = textAvailable; return this; }

        /**
         * Stores the ECC200 module rows in a supported square or rectangular layout; validation
         * occurs on build.
         * @param rows the ECC200 module rows in a supported square or rectangular layout
         * @return this builder
         */
        public Builder rows(final int rows) { this.rows = rows; return this; }

        /**
         * Stores the ECC200 module columns in a supported square or rectangular layout; validation
         * occurs on build.
         * @param columns the ECC200 module columns in a supported square or rectangular layout
         * @return this builder
         */
        public Builder columns(final int columns) { this.columns = columns; return this; }

        /**
         * Stores the ECI assignment; validation occurs on build.
         * @param eci the ECI assignment, 0..999999, or empty when absent
         * @return this builder
         */
        public Builder eci(final OptionalInt eci) { this.eci = eci; return this; }

        /**
         * Sets a present eci.
         * @param eci present value
         * @return this builder
         */
        public Builder eci(final int eci) {
            return eci(OptionalInt.of(eci));
        }

        /**
         * Stores whether first-position FNC1 marks GS1; validation occurs on build.
         * @param gs1 whether first-position FNC1 marks GS1
         * @return this builder
         */
        public Builder gs1(final boolean gs1) { this.gs1 = gs1; return this; }

        /**
         * Stores the corrected-codeword count, 0..2178; not confidence; validation occurs on
         * build.
         * @param correctedCodewords the corrected-codeword count, 0..2178; not confidence
         * @return this builder
         */
        public Builder correctedCodewords(final int correctedCodewords) { this.correctedCodewords = correctedCodewords; return this; }

        /**
         * Stores the Macro header; validation occurs on build.
         * @param macro Macro header 5 or 6, or empty when absent
         * @return this builder
         */
        public Builder macro(final OptionalInt macro) { this.macro = macro; return this; }

        /**
         * Sets a present macro.
         * @param macro present value
         * @return this builder
         */
        public Builder macro(final int macro) {
            return macro(OptionalInt.of(macro));
        }

        /**
         * Stores the append index; validation occurs on build.
         * @param sequenceIndex zero-based index below the count, or empty without structured append
         * @return this builder
         */
        public Builder sequenceIndex(final OptionalInt sequenceIndex) {
            this.sequenceIndex = sequenceIndex;
            return this;
        }

        /**
         * Sets a present sequence index.
         * @param sequenceIndex present value
         * @return this builder
         */
        public Builder sequenceIndex(final int sequenceIndex) {
            return sequenceIndex(OptionalInt.of(sequenceIndex));
        }

        /**
         * Stores the append count; validation occurs on build.
         * @param sequenceCount append count, 2..16, or empty without structured append
         * @return this builder
         */
        public Builder sequenceCount(final OptionalInt sequenceCount) {
            this.sequenceCount = sequenceCount;
            return this;
        }

        /**
         * Sets a present sequence count.
         * @param sequenceCount present value
         * @return this builder
         */
        public Builder sequenceCount(final int sequenceCount) {
            return sequenceCount(OptionalInt.of(sequenceCount));
        }

        /**
         * Stores the append file ID; validation occurs on build.
         * @param sequenceFileId file ID, 1..64516, or empty without structured append
         * @return this builder
         */
        public Builder sequenceFileId(final OptionalInt sequenceFileId) {
            this.sequenceFileId = sequenceFileId;
            return this;
        }

        /**
         * Sets a present sequence file id.
         * @param sequenceFileId present value
         * @return this builder
         */
        public Builder sequenceFileId(final int sequenceFileId) {
            return sequenceFileId(OptionalInt.of(sequenceFileId));
        }

        /**
         * Stores whether the reader-programming header is present; validation occurs on build.
         * @param readerProgramming whether the reader-programming header is present
         * @return this builder
         */
        public Builder readerProgramming(final boolean readerProgramming) { this.readerProgramming = readerProgramming; return this; }

        /**
         * Stores the FNC1 position; validation occurs on build.
         * @param fnc1Position FNC1 position, 1 GS1 or 2 second, or empty when absent
         * @return this builder
         */
        public Builder fnc1Position(final OptionalInt fnc1Position) {
            this.fnc1Position = fnc1Position;
            return this;
        }

        /**
         * Sets a present fnc1 position.
         * @param fnc1Position present value
         * @return this builder
         */
        public Builder fnc1Position(final int fnc1Position) {
            return fnc1Position(OptionalInt.of(fnc1Position));
        }

        /**
         * Stores the second-position indicator; validation occurs on build.
         * @param applicationIndicator 66..91, 98..123 or 130..229 for position 2, else empty
         * @return this builder
         */
        public Builder applicationIndicator(final OptionalInt applicationIndicator) {
            this.applicationIndicator = applicationIndicator;
            return this;
        }

        /**
         * Sets a present application indicator.
         * @param applicationIndicator present value
         * @return this builder
         */
        public Builder applicationIndicator(final int applicationIndicator) {
            return applicationIndicator(OptionalInt.of(applicationIndicator));
        }

        /**
         * Validates properties and creates a new immutable snapshot.
         * @return a new independent immutable value
         * @throws IllegalArgumentException if property values are inconsistent
         * @throws NullPointerException if any optional wrapper is null
         */
        public DataMatrixDetails build() {
            return new DataMatrixDetails(payloadBytes, textAvailable, rows, columns, eci, gs1,
                    correctedCodewords, macro, sequenceIndex, sequenceCount, sequenceFileId,
                    readerProgramming, fnc1Position, applicationIndicator);
        }
    }
}
