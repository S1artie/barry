// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.output;

import java.util.Objects;
import java.util.Optional;
import java.util.OptionalInt;

/** Immutable Compact or Full-Range Aztec evidence with exact bytes independent of text. */
public final class AztecDetails implements ExactPayloadDetails {
    private static final int MAX_BYTES = 8192;
    private static final int MAX_ECI = 1664;
    private static final int HEADER_LENGTH = 11;

    private final byte[] payloadBytes;
    private final boolean textAvailable;
    private final boolean compact;
    private final int layers;
    private final int dataCodewords;
    private final int correctedCodewords;
    private final int modeCorrectedCodewords;
    private final EciControl[] eciControls;
    private final boolean gs1;
    private final boolean readerInitialization;
    private final OptionalInt sequenceIndex;
    private final OptionalInt sequenceCount;
    private final Optional<byte[]> sequenceIdBytes;

    /** One ECI assignment at an offset in the original decoded payload. */
    public static final class EciControl {
        private final int offset;
        private final int assignment;

        /**
         * Creates an ECI transition. The offset is checked against the payload on details build.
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
         * Returns the byte position where this transition applies.
         * @return the zero-based offset in the decoded payload bytes
         */
        public int getOffset() { return offset; }

        /**
         * Returns the recorded assignment without filtering unknown charsets.
         * @return the ECI assignment, 0 through 999999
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

            static EciControl fromNative(final int offset, final int assignment) {
                return new EciControl(offset, assignment);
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

    // Native arrays are fresh, exclusive copies. Builder arrays must be snapshotted.
    private AztecDetails(final byte[] payload, final int[] wire, final byte[] sequenceId) {
        this(payload, flag(wire, 0), flag(wire, 1), wire[2], wire[3], wire[4], wire[5],
                controls(wire), flag(wire, 7), flag(wire, 8),
                OutputSupport.optionalInt(wire[9], -1), OutputSupport.optionalInt(wire[10], 0),
                wireId(sequenceId), true);
    }

    private AztecDetails(final byte[] payloadBytes, final boolean textAvailable,
            final boolean compact, final int layers, final int dataCodewords,
            final int correctedCodewords, final int modeCorrectedCodewords,
            final EciControl[] eciControls, final boolean gs1, final boolean readerInitialization,
            final OptionalInt sequenceIndex, final OptionalInt sequenceCount,
            final Optional<byte[]> sequenceIdBytes,
            final boolean freshArrays) {
        Objects.requireNonNull(sequenceIdBytes);
        final boolean appendValid = OutputSupport.validAppend(sequenceIndex, sequenceCount, 2, 26);
        final int idLength = sequenceIdBytes.isPresent() ? sequenceIdBytes.get().length : 0;
        if (payloadBytes == null || eciControls == null
                || payloadBytes.length > MAX_BYTES - idLength
                || eciControls.length > MAX_ECI || layers < 1 || layers > (compact ? 4 : 32)) {
            throw invalid();
        }
        final int wordWidth = layers <= 2 ? 6 : layers <= 8 ? 8 : layers <= 22 ? 10 : 12;
        final int total = ((compact ? 88 : 112) + 16 * layers) * layers / wordWidth;
        // The reader-init bit must turn the encoded count into an out-of-capacity value.
        final int readerFlag = compact ? 32 : 1024;
        if (dataCodewords < 1 || dataCodewords > Math.min(total - 3, compact ? 64 : 2048)
                || correctedCodewords < 0 || correctedCodewords > total - dataCodewords
                || modeCorrectedCodewords < 0 || modeCorrectedCodewords > (compact ? 5 : 6)
                || (readerInitialization && ((compact ? layers != 1 : layers > 22)
                        || dataCodewords > readerFlag || dataCodewords + readerFlag <= total))) {
            throw invalid();
        }
        if (!appendValid || (sequenceIdBytes.isPresent()
                && (!sequenceCount.isPresent() || idLength == 0))) {
            throw invalid();
        }
        final EciControl[] controls = freshArrays ? eciControls : eciControls.clone();
        int previous = 0;
        for (final EciControl control : controls) {
            if (control == null || control.offset < previous || control.offset > payloadBytes.length)
                throw invalid();
            previous = control.offset;
        }
        this.payloadBytes = freshArrays ? payloadBytes : payloadBytes.clone();
        this.textAvailable = textAvailable;
        this.compact = compact;
        this.layers = layers;
        this.dataCodewords = dataCodewords;
        this.correctedCodewords = correctedCodewords;
        this.modeCorrectedCodewords = modeCorrectedCodewords;
        this.eciControls = controls;
        this.gs1 = gs1;
        this.readerInitialization = readerInitialization;
        this.sequenceIndex = sequenceIndex;
        this.sequenceCount = sequenceCount;
        this.sequenceIdBytes = freshArrays ? sequenceIdBytes : sequenceIdBytes.map(byte[]::clone);
    }

    private static IllegalArgumentException invalid() {
        return new IllegalArgumentException("invalid Aztec evidence");
    }

    private static Optional<byte[]> wireId(final byte[] value) {
        if (value == null) throw invalid();
        return value.length == 0 ? Optional.empty() : Optional.of(value);
    }

    private static boolean flag(final int[] wire, final int index) {
        if (wire == null || wire.length < HEADER_LENGTH || (wire[index] != 0 && wire[index] != 1))
            throw invalid();
        return wire[index] != 0;
    }

    private static EciControl[] controls(final int[] wire) {
        final int count = wire[6];
        if (count < 0 || count > MAX_ECI || wire.length != HEADER_LENGTH + 2 * count)
            throw invalid();
        final EciControl[] controls = new EciControl[count];
        for (int i = 0, word = HEADER_LENGTH; i < count; i++, word += 2) {
            controls[i] = new EciControl(wire[word], wire[word + 1]);
        }
        return controls;
    }

    /**
     * Returns the exact decoded payload, excluding the append header.
     * @return a nonnull defensive copy
     */
    @Override
    public byte[] getPayloadBytes() { return payloadBytes.clone(); }

    /** {@inheritDoc} */
    @Override
    public boolean isTextAvailable() { return textAvailable; }

    /**
     * Identifies the Aztec variant.
     * @return true for Compact, false for Full-Range
     */
    public boolean isCompact() { return compact; }

    /**
     * Returns the encoded layer count.
     * @return 1–4 for Compact or 1–32 for Full-Range
     */
    public int getLayers() { return layers; }

    /**
     * Returns the number of data codewords declared by the mode.
     * @return data codeword count, excluding parity
     */
    public int getDataCodewords() { return dataCodewords; }

    /**
     * Returns the payload correction count, not a confidence score.
     * @return corrected codewords in the payload stream, excluding mode corrections
     */
    public int getCorrectedCodewords() { return correctedCodewords; }

    /**
     * Returns the mode-message correction count.
     * @return the number of corrected four-bit mode codewords
     */
    public int getModeCorrectedCodewords() { return modeCorrectedCodewords; }

    /**
     * Returns transitions in stream order, including transitions at the same offset.
     * @return a nonnull defensive copy of the ordered ECI controls
     */
    public EciControl[] getEciControls() { return eciControls.clone(); }

    /**
     * Reports the leading GS1 control without interpreting application identifiers.
     * @return true for a first-position FNC1 control
     */
    public boolean isGs1() { return gs1; }

    /**
     * Reports reader initialization metadata; no command is executed.
     * @return whether the mode marks reader initialization
     */
    public boolean isReaderInitialization() { return readerInitialization; }

    /**
     * Returns this part's position in a structured-append sequence.
     * @return zero-based index, or empty without structured append
     */
    public OptionalInt getSequenceIndex() { return sequenceIndex; }

    /**
     * Returns the declared count without assembling separate parts.
     * @return count from 2 through 26, or empty without structured append
     */
    public OptionalInt getSequenceCount() { return sequenceCount; }

    /**
     * Returns the exact optional structured-append identifier bytes, excluding delimiters.
     * @return a fresh copy of the nonempty identifier, or an empty optional when absent
     */
    public Optional<byte[]> getSequenceIdBytes() { return sequenceIdBytes.map(byte[]::clone); }

    /**
     * Creates a builder with fixed payload and mode data. Text defaults to available; correction
     * counts are zero, flags are false, and the ECI array and optional append metadata are empty.
     * Supply the append index and count together, with or without a nonempty identifier.
     * The payload and identifier can contain a combined total of at most 8192 bytes.
     * Arrays are retained until build, which snapshots them without affecting earlier builds.
     * @param payloadBytes exact decoded payload excluding the structured-append header
     * @param compact true for Compact, false for Full-Range
     * @param layers layer count, 1–4 for Compact or 1–32 for Full-Range
     * @param dataCodewords data codeword count within the capacity of that mode
     * @return a new reusable builder
     */
    public static Builder builder(final byte[] payloadBytes, final boolean compact,
            final int layers, final int dataCodewords) {
        return new Builder(payloadBytes, compact, layers, dataCodewords);
    }

    /** Mutable construction state; validation and defensive copying occur on build. */
    public static final class Builder {
        static AztecDetails fromNative(final byte[] payload, final int[] wire,
                final byte[] sequenceId) {
            return new AztecDetails(payload, wire, sequenceId);
        }


        private final byte[] payloadBytes;
        private final boolean compact;
        private final int layers;
        private final int dataCodewords;
        private boolean textAvailable = true;
        private int correctedCodewords;
        private int modeCorrectedCodewords;
        private EciControl[] eciControls = new EciControl[0];
        private boolean gs1;
        private boolean readerInitialization;
        private OptionalInt sequenceIndex = OptionalInt.empty();
        private OptionalInt sequenceCount = OptionalInt.empty();
        private Optional<byte[]> sequenceIdBytes = Optional.empty();

        private Builder(final byte[] payloadBytes, final boolean compact, final int layers,
                final int dataCodewords) {
            this.payloadBytes = payloadBytes;
            this.compact = compact;
            this.layers = layers;
            this.dataCodewords = dataCodewords;
        }

        /**
         * Sets whether Unicode presentation is available, independently of the exact bytes.
         * @param textAvailable true even for available empty text
         * @return this builder
         */
        public Builder textAvailable(final boolean textAvailable) {
            this.textAvailable = textAvailable; return this;
        }

        /**
         * Sets the payload-stream correction count.
         * @param correctedCodewords count within the payload correction-word budget
         * @return this builder
         */
        public Builder correctedCodewords(final int correctedCodewords) {
            this.correctedCodewords = correctedCodewords; return this;
        }

        /**
         * Sets the independent mode-message correction count.
         * @param modeCorrectedCodewords count within the mode correction-word budget
         * @return this builder
         */
        public Builder modeCorrectedCodewords(final int modeCorrectedCodewords) {
            this.modeCorrectedCodewords = modeCorrectedCodewords; return this;
        }

        /**
         * Sets ECI transitions without sorting or coalescing equal offsets.
         * @param eciControls nonnull array in nondecreasing payload-byte offset order
         * @return this builder
         */
        public Builder eciControls(final EciControl[] eciControls) {
            this.eciControls = eciControls; return this;
        }

        /**
         * Sets the leading GS1 FNC1 indicator.
         * @param gs1 whether a leading FNC1 control was found
         * @return this builder
         */
        public Builder gs1(final boolean gs1) { this.gs1 = gs1; return this; }

        /**
         * Sets reader initialization metadata only.
         * @param readerInitialization whether the mode marks reader initialization
         * @return this builder
         */
        public Builder readerInitialization(final boolean readerInitialization) {
            this.readerInitialization = readerInitialization; return this;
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
         * @param sequenceCount count in 2 through 26, or empty without structured append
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
         * Sets the exact structured-append identifier bytes, without interpreting them as text.
         * @param sequenceIdBytes optional nonempty identifier; requires an append index and count
         * @return this builder
         */
        public Builder sequenceIdBytes(final Optional<byte[]> sequenceIdBytes) {
            this.sequenceIdBytes = sequenceIdBytes; return this;
        }

        /**
         * Sets a present sequence id bytes.
         * @param sequenceIdBytes nonnull present value
         * @return this builder
         * @throws NullPointerException if the value is null
         */
        public Builder sequenceIdBytes(final byte[] sequenceIdBytes) {
            return sequenceIdBytes(Optional.of(sequenceIdBytes));
        }

        /**
         * Validates the metadata and snapshots all arrays.
         * @return a new independent immutable value
         * @throws IllegalArgumentException if mode, corrections, arrays or controls are invalid
         * @throws NullPointerException if any optional wrapper is null
         */
        public AztecDetails build() {
            return new AztecDetails(payloadBytes, textAvailable, compact, layers, dataCodewords,
                    correctedCodewords, modeCorrectedCodewords, eciControls, gs1,
                    readerInitialization, sequenceIndex, sequenceCount, sequenceIdBytes, false);
        }
    }
}
