// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.output;

import de.firehead.barry.symbologies.QrSubtype;
import java.util.Objects;
import java.util.OptionalInt;

/**
 * Immutable QR subtype and headers. Text may be empty; re-encoding it does not recover exact
 * original byte segments.
 */
public final class QRDetails implements BarcodeDetails {
    private static final String DETECTION_ONLY = "DETECTION_ONLY";
    private static final String[] LEVELS = {"L", "M", "Q", "H", DETECTION_ONLY};

    private final QrSubtype subtype;
    private final int version;
    private final String errorCorrection;
    private final int mask;
    private final int correctedCodewords;
    private final OptionalInt fnc1;
    private final OptionalInt applicationIndicator;
    private final OptionalInt sequenceIndex;
    private final OptionalInt sequenceCount;
    private final OptionalInt sequenceParity;

    /** Validates the native header and projects exactly its canonical absence encodings. */
    private QRDetails(final int[] wire) {
        this(wireSubtype(wire), wire[0], LEVELS[wire[1]], wire[2], wire[3],
                OutputSupport.optionalInt(wire[4], 0), OutputSupport.optionalInt(wire[5], -1),
                OutputSupport.optionalInt(wire[6], -1), OutputSupport.optionalInt(wire[7], 0),
                OutputSupport.optionalInt(wire[8], -1));
    }

    private static QrSubtype wireSubtype(final int[] wire) {
        if (wire.length != 10 || wire[1] < 0 || wire[1] >= LEVELS.length)
            throw new IllegalStateException("invalid native QR metadata");
        switch (wire[9]) {
            case 1: return QrSubtype.MODEL_1;
            case 2: return QrSubtype.MODEL_2;
            case 3: return QrSubtype.MICRO_QR;
            default: throw new IllegalStateException("invalid native QR subtype");
        }
    }

    /** Maximum correction count for the observed version and ECC; -1 means illegal. */
    private static int correctionLimit(final QrSubtype subtype, final int version,
            final String level, final int mask) {
        if (subtype == null || level == null || version < 1 || mask < 0) return -1;
        if (subtype != QrSubtype.MICRO_QR) {
            if (mask > 7 || !("L".equals(level) || "M".equals(level)
                    || "Q".equals(level) || "H".equals(level))) return -1;
            if (subtype == QrSubtype.MODEL_1) return version <= 14 ? 396 : -1;
            return version <= 40 ? 3706 : -1;
        }
        if (mask > 3) return -1;
        switch (version) {
            case 1: return DETECTION_ONLY.equals(level) ? 0 : -1;
            case 2: return "L".equals(level) ? 5 : "M".equals(level) ? 6 : -1;
            case 3: return "L".equals(level) ? 6 : "M".equals(level) ? 8 : -1;
            case 4: return "L".equals(level) ? 8 : "M".equals(level) ? 10
                    : "Q".equals(level) ? 14 : -1;
            default: return -1;
        }
    }

    /**
     * Validates the same QR header ranges for builders and native assembly.
     * @param subtype required physical QR encoding
     * @param version version, 1..14 for Model 1, 1..40 for Model 2, or 1..4 for Micro
     * @param errorCorrection correction level supported by the subtype and version
     * @param mask mask index, 0..7 for Model 1/2 or 0..3 for Micro
     * @param correctedCodewords nonnegative correction count within the subtype and ECC limit
     * @param fnc1 optional FNC1 position, 1 first or 2 second
     * @param applicationIndicator optional indicator, required for second-position FNC1 only
     * @param sequenceIndex optional zero-based append index
     * @param sequenceCount optional append count, 1..16
     * @param sequenceParity optional append parity byte, 0..255
     * @throws IllegalArgumentException if headers or their presence are inconsistent
     * @throws NullPointerException if any optional wrapper is null
     */
    private QRDetails(final QrSubtype subtype, final int version, final String errorCorrection,
            final int mask,
            final int correctedCodewords, final OptionalInt fnc1,
            final OptionalInt applicationIndicator, final OptionalInt sequenceIndex,
            final OptionalInt sequenceCount, final OptionalInt sequenceParity) {
        Objects.requireNonNull(fnc1);
        Objects.requireNonNull(applicationIndicator);
        Objects.requireNonNull(sequenceParity);
        final boolean appendValid = OutputSupport.validAppend(sequenceIndex, sequenceCount, 1, 16);
        final boolean secondPosition = fnc1.isPresent() && fnc1.getAsInt() == 2;
        if (correctedCodewords < 0
                || correctedCodewords > correctionLimit(subtype, version, errorCorrection, mask)
                || (subtype != QrSubtype.MODEL_2 && fnc1.isPresent())
                || (subtype == QrSubtype.MICRO_QR && sequenceCount.isPresent())
                || (fnc1.isPresent() && fnc1.getAsInt() != 1 && !secondPosition)
                || secondPosition != applicationIndicator.isPresent()
                || (secondPosition && !validIndicator(applicationIndicator.getAsInt()))
                || !appendValid || sequenceCount.isPresent() != sequenceParity.isPresent()
                || (sequenceParity.isPresent()
                    && (sequenceParity.getAsInt() < 0 || sequenceParity.getAsInt() > 255))) {
            throw new IllegalArgumentException("invalid QR metadata");
        }
        this.subtype = subtype;
        this.version = version;
        this.errorCorrection = errorCorrection;
        this.mask = mask;
        this.correctedCodewords = correctedCodewords;
        this.fnc1 = fnc1;
        this.applicationIndicator = applicationIndicator;
        this.sequenceIndex = sequenceIndex;
        this.sequenceCount = sequenceCount;
        this.sequenceParity = sequenceParity;
    }

    private static boolean validIndicator(final int value) {
        return value >= 0 && value <= 99 || value >= 165 && value <= 190
                || value >= 197 && value <= 222;
    }

    /**
     * Returns the required physical QR encoding.
     * @return Model 1, Model 2 or Micro QR
     */
    public QrSubtype getSubtype() { return subtype; }

    /**
     * Returns the version within the observed subtype.
     * @return 1..14 for Model 1, 1..40 for Model 2, or 1..4 for Micro
     */
    public int getVersion() { return version; }

    /**
     * Returns the nonnull correction level.
     * @return L, M, Q or H where supported, or {@code DETECTION_ONLY} for Micro version 1
     */
    public String getErrorCorrection() { return errorCorrection; }

    /**
     * Returns the data-mask index.
     * @return 0..7 for Model 1/2, or 0..3 for Micro
     */
    public int getMask() { return mask; }

    /**
     * Returns the corrected-codeword count, not a confidence measure.
     * @return nonnegative correction count; zero for detection-only Micro version 1
     */
    public int getCorrectedCodewords() { return correctedCodewords; }

    /**
     * Returns the FNC1 position: 1 first or 2 second.
     * @return the FNC1 position, or empty when absent
     */
    public OptionalInt getFnc1() { return fnc1; }

    /**
     * Returns the second-position indicator, 0..99, 165..190 or 197..222.
     * @return the indicator, or empty without second-position FNC1
     */
    public OptionalInt getApplicationIndicator() { return applicationIndicator; }

    /**
     * Returns the zero-based append index below the count.
     * @return the append index, or empty without structured append
     */
    public OptionalInt getSequenceIndex() { return sequenceIndex; }

    /**
     * Returns the append count, 1..16.
     * @return the append count, or empty without structured append
     */
    public OptionalInt getSequenceCount() { return sequenceCount; }

    /**
     * Returns the append parity byte, 0..255.
     * @return the parity byte, or empty without structured append
     */
    public OptionalInt getSequenceParity() { return sequenceParity; }

    /** {@inheritDoc} */
    @Override
    public boolean isTextAvailable() { return true; }

    /**
     * Creates a reusable builder seeded with the physical subtype, version, level and mask.
     *
     * <p>{@code correctedCodewords} defaults to zero and optional headers default to empty.
     * All properties remain configurable. Setters retain arguments; build validates them.
     * An append index, count and parity byte must be supplied together and are forbidden for
     * Micro. FNC1 is only available for Model 2.
     * Reusing this builder cannot change earlier immutable values.
     * @param subtype required physical QR encoding
     * @param version version within the subtype
     * @param errorCorrection correction level supported by the subtype and version
     * @param mask data-mask index within the subtype
     * @return a new builder
     */
    public static Builder builder(final QrSubtype subtype, final int version,
            final String errorCorrection, final int mask) {
        return new Builder(subtype, version, errorCorrection, mask);
    }

    /**
     * Mutable, call-confined construction state. Validation and defensive snapshots occur in
     * {@link #build()}.
     */
    public static final class Builder {
        static QRDetails fromNative(final int[] wire) {
            return new QRDetails(wire);
        }


        private QrSubtype subtype;
        private int version;
        private String errorCorrection;
        private int mask;
        private int correctedCodewords = 0;
        private OptionalInt fnc1 = OptionalInt.empty();
        private OptionalInt applicationIndicator = OptionalInt.empty();
        private OptionalInt sequenceIndex = OptionalInt.empty();
        private OptionalInt sequenceCount = OptionalInt.empty();
        private OptionalInt sequenceParity = OptionalInt.empty();

        private Builder(final QrSubtype subtype, final int version,
                final String errorCorrection, final int mask) {
            this.subtype = subtype;
            this.version = version;
            this.errorCorrection = errorCorrection;
            this.mask = mask;
        }

        /**
         * Stores the required physical QR encoding; validation occurs on build.
         * @param subtype Model 1, Model 2 or Micro QR
         * @return this builder
         */
        public Builder subtype(final QrSubtype subtype) { this.subtype = subtype; return this; }

        /**
         * Stores the QR version; validation occurs on build.
         * @param version version within the subtype
         * @return this builder
         */
        public Builder version(final int version) { this.version = version; return this; }

        /**
         * Stores the correction level; validation occurs on build.
         * @param errorCorrection nonnull correction level supported by the subtype and version
         * @return this builder
         */
        public Builder errorCorrection(final String errorCorrection) { this.errorCorrection = errorCorrection; return this; }

        /**
         * Stores the data-mask index; validation occurs on build.
         * @param mask data-mask index within the subtype
         * @return this builder
         */
        public Builder mask(final int mask) { this.mask = mask; return this; }

        /**
         * Stores the corrected-codeword count, not confidence; validation occurs on build.
         * @param correctedCodewords nonnegative count within the subtype and ECC limit
         * @return this builder
         */
        public Builder correctedCodewords(final int correctedCodewords) { this.correctedCodewords = correctedCodewords; return this; }

        /**
         * Stores the FNC1 position; validation occurs on build.
         * @param fnc1 optional FNC1 position, 1 first or 2 second
         * @return this builder
         */
        public Builder fnc1(final OptionalInt fnc1) { this.fnc1 = fnc1; return this; }

        /**
         * Sets a present fnc1.
         * @param fnc1 present value
         * @return this builder
         */
        public Builder fnc1(final int fnc1) {
            return fnc1(OptionalInt.of(fnc1));
        }

        /**
         * Stores the second-position indicator; validation occurs on build.
         * @param applicationIndicator 0..99, 165..190 or 197..222 for position 2, else empty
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
         * @param sequenceCount append count, 1..16, or empty without structured append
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
         * Stores the append parity byte; validation occurs on build.
         * @param sequenceParity parity byte, 0..255, or empty without structured append
         * @return this builder
         */
        public Builder sequenceParity(final OptionalInt sequenceParity) {
            this.sequenceParity = sequenceParity;
            return this;
        }

        /**
         * Sets a present sequence parity.
         * @param sequenceParity present value
         * @return this builder
         */
        public Builder sequenceParity(final int sequenceParity) {
            return sequenceParity(OptionalInt.of(sequenceParity));
        }

        /**
         * Validates properties and creates a new immutable snapshot.
         * @return a new independent immutable value
         * @throws IllegalArgumentException if property values are inconsistent
         * @throws NullPointerException if any optional wrapper is null
         */
        public QRDetails build() {
            return new QRDetails(subtype, version, errorCorrection, mask, correctedCodewords,
                    fnc1, applicationIndicator, sequenceIndex, sequenceCount, sequenceParity);
        }
    }
}
