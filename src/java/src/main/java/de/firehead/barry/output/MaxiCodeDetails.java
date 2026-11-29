// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.output;

import java.util.Objects;
import java.util.Optional;
import java.util.OptionalInt;

/**
 * Immutable MaxiCode evidence with exact payload bytes independent of presentation.
 *
 * <p>Decoded text uses Latin-1 by default and for ECI 3, and strict UTF-8 for ECI 26.
 * Unsupported assignments or invalid declared text leave the exact bytes available.
 * Structured-append parts are not reassembled.
 */
public final class MaxiCodeDetails implements ExactPayloadDetails {
    private static final int CAPACITY = 144;
    private static final int HEADER_LENGTH = 7;

    private final byte[] payloadBytes;
    private final boolean textAvailable;
    private final int mode;
    private final Optional<String> postalCode;
    private final Optional<String> countryCode;
    private final Optional<String> serviceClass;
    private final int primaryCorrectedCodewords;
    private final int secondaryCorrectedCodewords;
    private final EciControl[] eciControls;
    private final OptionalInt sequenceIndex;
    private final OptionalInt sequenceCount;

    /** One ECI assignment at an offset in the original decoded payload. */
    public static final class EciControl {
        private final int offset;
        private final int assignment;

        /**
         * Creates an ECI transition. The offset is checked against the payload at details build.
         * @param offset zero-based payload-byte offset, possibly at the end
         * @param assignment ECI number, 0 through 999999
         * @throws IllegalArgumentException for a negative offset or invalid assignment
         */
        private EciControl(final int offset, final int assignment) {
            if (offset < 0 || assignment < 0 || assignment > 999999) throw invalid();
            this.offset = offset;
            this.assignment = assignment;
        }

        /**
         * Locates this transition in the exact message.
         * @return the zero-based payload-byte offset
         */
        public int getOffset() { return offset; }

        /**
         * Returns the assignment without filtering unknown charsets.
         * @return the recorded ECI number
         */
        public int getAssignment() { return assignment; }

        /**
         * Creates a builder seeded with the observed ECI control.
         * @param offset byte offset in the decoded payload
         * @param assignment ECI assignment
         * @return a new builder
         */
        public static Builder builder(final int offset, final int assignment) {
            return new Builder(offset, assignment);
        }

        /** Mutable, call-confined construction state. */
        public static final class Builder {
            private int offset;
            private int assignment;

            private Builder(final int offset, final int assignment) {
                this.offset = offset;
                this.assignment = assignment;
            }

            /**
             * Sets the byte offset in the decoded payload.
             * @param offset byte offset in the decoded payload
             * @return this builder
             */
            public Builder offset(final int offset) {
                this.offset = offset;
                return this;
            }

            /**
             * Sets the ECI assignment.
             * @param assignment ECI assignment
             * @return this builder
             */
            public Builder assignment(final int assignment) {
                this.assignment = assignment;
                return this;
            }

            /**
             * Validates and constructs an immutable snapshot.
             * @return an independent value
             * @throws IllegalArgumentException if the supplied evidence is invalid
             */
            public EciControl build() { return new EciControl(offset, assignment); }
        }
    }

    // Only the internal assembler supplies the exclusive, newly allocated JNI payload.
    private MaxiCodeDetails(final byte[] payload, final int[] wire, final String postalCode,
            final String countryCode, final String serviceClass) {
        this(payload, textFlag(wire), wire[1], Optional.ofNullable(postalCode),
                Optional.ofNullable(countryCode), Optional.ofNullable(serviceClass), wire[2],
                wire[3], controls(wire), OutputSupport.optionalInt(wire[4], -1),
                OutputSupport.optionalInt(wire[5], 0), true);
    }

    private MaxiCodeDetails(final byte[] payloadBytes, final boolean textAvailable,
            final int mode, final Optional<String> postalCode, final Optional<String> countryCode,
            final Optional<String> serviceClass, final int primaryCorrectedCodewords,
            final int secondaryCorrectedCodewords, final EciControl[] eciControls,
            final OptionalInt sequenceIndex, final OptionalInt sequenceCount,
            final boolean freshArrays) {
        Objects.requireNonNull(postalCode);
        Objects.requireNonNull(countryCode);
        Objects.requireNonNull(serviceClass);
        final boolean appendValid = OutputSupport.validAppend(sequenceIndex, sequenceCount, 2, 8);
        if (mode < 2 || mode > 6 || payloadBytes == null || payloadBytes.length > CAPACITY
                || eciControls == null || eciControls.length > CAPACITY
                || primaryCorrectedCodewords < 0 || primaryCorrectedCodewords > 10
                || secondaryCorrectedCodewords < 0
                || secondaryCorrectedCodewords > (mode == 5 ? 56 : 40) || !appendValid) {
            throw invalid();
        }
        if (mode == 2 || mode == 3) {
            if (!postalCode.isPresent() || !countryCode.isPresent() || !serviceClass.isPresent()
                    || !(mode == 2 ? digits(postalCode.get(), 1, 9)
                                   : setAPostalCode(postalCode.get()))
                    || !digits(countryCode.get(), 3, 3) || !digits(serviceClass.get(), 3, 3)) {
                throw invalid();
            }
        } else if (postalCode.isPresent() || countryCode.isPresent() || serviceClass.isPresent()) {
            throw invalid();
        }
        final EciControl[] snapshot = freshArrays ? eciControls : eciControls.clone();
        int previous = 0;
        for (final EciControl control : snapshot) {
            if (control == null || control.offset < previous || control.offset > payloadBytes.length
                    || textAvailable && control.assignment != 3 && control.assignment != 26)
                throw invalid();
            previous = control.offset;
        }
        this.payloadBytes = freshArrays ? payloadBytes : payloadBytes.clone();
        this.textAvailable = textAvailable;
        this.mode = mode;
        this.postalCode = postalCode;
        this.countryCode = countryCode;
        this.serviceClass = serviceClass;
        this.primaryCorrectedCodewords = primaryCorrectedCodewords;
        this.secondaryCorrectedCodewords = secondaryCorrectedCodewords;
        this.eciControls = snapshot;
        this.sequenceIndex = sequenceIndex;
        this.sequenceCount = sequenceCount;
    }

    private static IllegalArgumentException invalid() {
        return new IllegalArgumentException("invalid MaxiCode evidence");
    }

    private static boolean digits(final String text, final int minimum, final int maximum) {
        if (text.length() < minimum || text.length() > maximum) return false;
        for (int i = 0; i < text.length(); i++) {
            final char code = text.charAt(i);
            if (code < '0' || code > '9') return false;
        }
        return true;
    }

    private static boolean setAPostalCode(final String text) {
        if (text.length() != 6) return false;
        for (int i = 0; i < text.length(); i++) {
            final char code = text.charAt(i);
            if (!(code >= 'A' && code <= 'Z' || code == ' ' || code >= 34 && code <= 58))
                return false;
        }
        return true;
    }

    private static boolean textFlag(final int[] wire) {
        if (wire == null || wire.length < HEADER_LENGTH || (wire[0] != 0 && wire[0] != 1))
            throw invalid();
        return wire[0] != 0;
    }

    private static EciControl[] controls(final int[] wire) {
        final int count = wire[6];
        if (count < 0 || count > CAPACITY || wire.length != HEADER_LENGTH + 2 * count)
            throw invalid();
        final EciControl[] result = new EciControl[count];
        for (int i = 0, word = HEADER_LENGTH; i < count; i++, word += 2) {
            result[i] = new EciControl(wire[word], wire[word + 1]);
        }
        return result;
    }

    /**
     * Returns the exact message. In carrier modes 2/3 this is the secondary message only;
     * no primary shipping digits are injected, and any encoded carrier header is kept.
     * In modes 4–6 it includes the message-bearing primary and secondary data.
     * @return a nonnull defensive copy of the message bytes
     */
    @Override
    public byte[] getPayloadBytes() { return payloadBytes.clone(); }

    /** {@inheritDoc} */
    @Override
    public boolean isTextAvailable() { return textAvailable; }

    /**
     * Returns the decoded mode. Mode 6 labels scanner-programming data without applying it.
     * @return mode 2 through 6
     */
    public int getMode() { return mode; }

    /**
     * Preserves encoded postal digits or Set A characters without trimming.
     * @return the postal code including leading zeros or space padding, or empty in modes 4–6
     */
    public Optional<String> getPostalCode() { return postalCode; }

    /**
     * Preserves the encoded country code without numeric normalization.
     * @return the three-digit country code, or empty in modes 4–6
     */
    public Optional<String> getCountryCode() { return countryCode; }

    /**
     * Preserves the encoded service class without numeric normalization.
     * @return the three-digit service class, or empty in modes 4–6
     */
    public Optional<String> getServiceClass() { return serviceClass; }

    /**
     * Counts changed codewords, not changed bits or correction capacity.
     * @return the number of changed primary six-bit codewords
     */
    public int getPrimaryCorrectedCodewords() { return primaryCorrectedCodewords; }

    /**
     * Counts changed codewords summed across the two secondary blocks.
     * @return the number of changed secondary six-bit codewords
     */
    public int getSecondaryCorrectedCodewords() { return secondaryCorrectedCodewords; }

    /**
     * Keeps the encoded order, including repeated transitions at the same offset.
     * @return a defensive copy of the ECI transitions in the returned message
     */
    public EciControl[] getEciControls() { return eciControls.clone(); }

    /**
     * Identifies the position of this individual structured-append part.
     * @return the zero-based part index, or empty without structured append
     */
    public OptionalInt getSequenceIndex() { return sequenceIndex; }

    /**
     * Reports the number of parts declared by the structured-append header.
     * @return the part count (2 through 8), or empty without structured append
     */
    public OptionalInt getSequenceCount() { return sequenceCount; }

    /**
     * Creates a builder. Text defaults to available, corrections to zero, the ECI array to empty,
     * and carrier and append metadata to absent. Mode 2 or 3 requires all three carrier fields.
     * The structured-append index and count must be supplied together.
     * Mutable inputs are retained until build, which snapshots them independently.
     * @param payloadBytes exact decoded message, at most 144 bytes
     * @param mode decoded mode, 2 through 6
     * @return a new reusable builder
     */
    public static Builder builder(final byte[] payloadBytes, final int mode) {
        return new Builder(payloadBytes, mode);
    }

    /** Mutable construction state; validation and defensive copying occur on build. */
    public static final class Builder {
        static MaxiCodeDetails fromNative(final byte[] payload, final int[] wire,
                final String postalCode, final String countryCode, final String serviceClass) {
            return new MaxiCodeDetails(payload, wire, postalCode, countryCode, serviceClass);
        }


        private final byte[] payloadBytes;
        private final int mode;
        private boolean textAvailable = true;
        private Optional<String> postalCode = Optional.empty();
        private Optional<String> countryCode = Optional.empty();
        private Optional<String> serviceClass = Optional.empty();
        private int primaryCorrectedCodewords;
        private int secondaryCorrectedCodewords;
        private EciControl[] eciControls = new EciControl[0];
        private OptionalInt sequenceIndex = OptionalInt.empty();
        private OptionalInt sequenceCount = OptionalInt.empty();

        private Builder(final byte[] payloadBytes, final int mode) {
            this.payloadBytes = payloadBytes;
            this.mode = mode;
        }

        /**
         * Sets Unicode presentation availability independently of the exact bytes.
         * @param textAvailable true even for available empty text
         * @return this builder
         */
        public Builder textAvailable(final boolean textAvailable) {
            this.textAvailable = textAvailable; return this;
        }

        /**
         * Sets the encoded postal code without trimming or normalization.
         * @param postalCode 1–9 ASCII digits for mode 2, six Set A printable characters for mode 3,
         *     or empty in modes 4–6
         * @return this builder
         */
        public Builder postalCode(final Optional<String> postalCode) {
            this.postalCode = postalCode; return this;
        }

        /**
         * Sets a present postal code.
         * @param postalCode nonnull present value
         * @return this builder
         * @throws NullPointerException if the value is null
         */
        public Builder postalCode(final String postalCode) {
            return postalCode(Optional.of(postalCode));
        }

        /**
         * Sets the encoded country code.
         * @param countryCode three ASCII digits for modes 2/3, or empty in modes 4–6
         * @return this builder
         */
        public Builder countryCode(final Optional<String> countryCode) {
            this.countryCode = countryCode; return this;
        }

        /**
         * Sets a present country code.
         * @param countryCode nonnull present value
         * @return this builder
         * @throws NullPointerException if the value is null
         */
        public Builder countryCode(final String countryCode) {
            return countryCode(Optional.of(countryCode));
        }

        /**
         * Sets the encoded service class.
         * @param serviceClass three ASCII digits for modes 2/3, or empty in modes 4–6
         * @return this builder
         */
        public Builder serviceClass(final Optional<String> serviceClass) {
            this.serviceClass = serviceClass; return this;
        }

        /**
         * Sets a present service class.
         * @param serviceClass nonnull present value
         * @return this builder
         * @throws NullPointerException if the value is null
         */
        public Builder serviceClass(final String serviceClass) {
            return serviceClass(Optional.of(serviceClass));
        }

        /**
         * Sets the number of changed primary six-bit codewords.
         * @param primaryCorrectedCodewords count from 0 through 10
         * @return this builder
         */
        public Builder primaryCorrectedCodewords(final int primaryCorrectedCodewords) {
            this.primaryCorrectedCodewords = primaryCorrectedCodewords; return this;
        }

        /**
         * Sets the number of changed six-bit codewords summed across the secondary blocks.
         * @param secondaryCorrectedCodewords count from 0 through 56 for mode 5, up to 40 otherwise
         * @return this builder
         */
        public Builder secondaryCorrectedCodewords(final int secondaryCorrectedCodewords) {
            this.secondaryCorrectedCodewords = secondaryCorrectedCodewords; return this;
        }

        /**
         * Sets ECI transitions without sorting or coalescing equal offsets.
         * @param eciControls nonnull array of up to 144 controls in nondecreasing offset order
         * @return this builder
         */
        public Builder eciControls(final EciControl[] eciControls) {
            this.eciControls = eciControls; return this;
        }

        /**
         * Sets the part's zero-based structured-append index.
         * @param sequenceIndex index in 0 through count-1, or empty without structured append
         * @return this builder
         */
        public Builder sequenceIndex(final OptionalInt sequenceIndex) {
            this.sequenceIndex = sequenceIndex; return this;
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
         * Sets the total number of structured-append parts.
         * @param sequenceCount count from 2 through 8, or empty without structured append
         * @return this builder
         */
        public Builder sequenceCount(final OptionalInt sequenceCount) {
            this.sequenceCount = sequenceCount; return this;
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
         * Validates metadata and snapshots all arrays.
         * @return a new independent immutable value
         * @throws IllegalArgumentException for invalid mode, fields, counts, arrays or controls
         * @throws NullPointerException if any optional wrapper is null
         */
        public MaxiCodeDetails build() {
            return new MaxiCodeDetails(payloadBytes, textAvailable, mode, postalCode, countryCode,
                    serviceClass, primaryCorrectedCodewords, secondaryCorrectedCodewords,
                    eciControls, sequenceIndex, sequenceCount, false);
        }
    }
}
