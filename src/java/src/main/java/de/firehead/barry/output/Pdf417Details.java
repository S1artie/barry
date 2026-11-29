// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.output;

import de.firehead.barry.symbologies.Pdf417Subtype;
import java.util.Objects;
import java.util.Optional;
import java.util.OptionalInt;

/**
 * Immutable PDF417-family bytes and control metadata, independent of native scratch.
 * <p>Exact bytes are authoritative. Available text, including valid empty text, differs from
 * unavailable text. Metadata construction validates layout and controls, not pixel recognition or
 * payload decoding. Macro segments are never automatically reassembled.
 * <p>Full/Compact layouts require {@code rows * columns <= 928} and more than parity plus one
 * codewords. Micro layouts and parity must match the fixed catalog. Available text permits only
 * charset controls 3 and 26.
 */
public final class Pdf417Details implements ExactPayloadDetails {
    /** Observed representation within the single PDF417 family. */
    public enum Variant {
        /** Full PDF417, with both row indicators and complete stop. */
        FULL,
        /** Compact PDF417 representation, not a separate symbology. */
        COMPACT,
        /** MicroPDF417, using its independent row-address and layout catalog. */
        MICRO;

        /**
         * Maps a native packet variant.
         * @param value transport code, 1..3
         * @return matching representation
         * @throws IllegalArgumentException if the code is unknown
         */
        static Variant fromNative(final int value) {
            switch (value) {
                case 1: return FULL;
                case 2: return COMPACT;
                case 3: return MICRO;
                default: throw invalid();
            }
        }
    }

    /** Immutable encountered ECI control; offsets count payload bytes, not characters. */
    public static final class EciControl {
        private final int offset;
        private final int control;
        private final int assignment;

        /**
         * Creates one validated ECI control.
         * @param offset the nonnegative zero-based payload-byte offset, bounded by the containing
         *     payload
         * @param control the ECI control: 927 charset, 926 general purpose or 925 user defined
         * @param assignment the assignment: 927/0..899, 926/900..810899 or 925/810900..811799
         * @throws IllegalArgumentException if the offset, control or assignment is invalid
         */
        private EciControl(final int offset, final int control, final int assignment) {
            if (offset < 0 || !(control == 927 && assignment >= 0 && assignment <= 899
                    || control == 926 && assignment >= 900 && assignment <= 810899
                    || control == 925 && assignment >= 810900 && assignment <= 811799)) throw invalid();
            this.offset = offset;
            this.control = control;
            this.assignment = assignment;
        }

        /**
         * Returns the zero-based payload-byte offset, bounded by its containing payload.
         * @return the nonnegative zero-based payload-byte offset, bounded by the containing payload
         */
        public int getOffset() { return offset; }

        /**
         * Returns the ECI control: 927 charset, 926 general purpose or 925 user defined.
         * @return the ECI control: 927 charset, 926 general purpose or 925 user defined
         */
        public int getControl() { return control; }

        /**
         * Returns the assignment: 927/0..899, 926/900..810899 or 925/810900..811799.
         * @return the assignment: 927/0..899, 926/900..810899 or 925/810900..811799
         */
        public int getAssignment() { return assignment; }


        /**
         * Creates a builder seeded with the observed ECI control.
         * @param offset byte offset in the decoded payload
         * @param control PDF417 ECI control codeword
         * @param assignment ECI assignment
         * @return a new builder
         */
        public static Builder builder(final int offset, final int control, final int assignment) {
            return new Builder(offset, control, assignment);
        }

        /** Mutable, call-confined construction state. */
        public static final class Builder {
            private int offset;
            private int control;
            private int assignment;

            private Builder(final int offset, final int control, final int assignment) {
                this.offset = offset;
                this.control = control;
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
             * Sets the PDF417 ECI control codeword.
             * @param control PDF417 ECI control codeword
             * @return this builder
             */
            public Builder control(final int control) {
                this.control = control;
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
            public EciControl build() { return new EciControl(offset, control, assignment); }
        }
    }

    /** One immutable Macro segment, preserving the leading-zero decimal file ID. */
    public static final class MacroDetails {
        private final int segmentIndex;
        private final String fileId;
        private final boolean lastSegment;
        private final int[] optionalFields;

        /**
         * Validates Macro identity and copies raw optional codewords.
         * @param segmentIndex zero-based index, 0..99998
         * @param fileId decimal identity in three-digit groups 000..899
         * @param lastSegment final-segment flag, not an assembly assertion
         * @param optionalFields nonnull raw codewords, at most 928 values in 0..928
         * @throws IllegalArgumentException if identity or optional codewords are invalid
         */
        private MacroDetails(final int segmentIndex, final String fileId, final boolean lastSegment,
                final int[] optionalFields) {
            this(segmentIndex, fileId, lastSegment, optionalFields, 0,
                    optionalFields == null ? -1 : optionalFields.length);
        }

        /**
         * Copies a validated Macro slice from a caller array or the counted native packet.
         * @param segmentIndex zero-based index, 0..99998
         * @param fileId decimal identity in three-digit groups 000..899
         * @param lastSegment final-segment flag
         * @param source nonnull validated source storage
         * @param offset start of the raw optional words
         * @param count number of words, 0..928
         * @throws IllegalArgumentException if identity or codeword values are invalid
         */
        private MacroDetails(final int segmentIndex, final String fileId,
                final boolean lastSegment, final int[] source, final int offset, final int count) {
            if (segmentIndex < 0 || segmentIndex > 99998 || fileId == null
                    || fileId.length() < 3 || fileId.length() > 2784 || fileId.length() % 3 != 0
                    || source == null || count < 0 || count > 928) throw invalid();
            for (int i = 0; i < fileId.length(); i++) {
                final char value = fileId.charAt(i);
                if (value < '0' || value > '9' || i % 3 == 0 && value > '8') throw invalid();
            }
            this.optionalFields = new int[count];
            for (int i = 0; i < count; i++) {
                final int value = source[offset + i];
                if (value < 0 || value > 928) throw invalid();
                this.optionalFields[i] = value;
            }
            this.segmentIndex = segmentIndex;
            this.fileId = fileId;
            this.lastSegment = lastSegment;
        }

        /**
         * Returns the zero-based segment index, 0..99998.
         * @return the zero-based segment index, 0..99998
         */
        public int getSegmentIndex() { return segmentIndex; }

        /**
         * Returns the nonnull 3..2784 ASCII-digit file ID, in three-digit groups 000..899.
         * @return the nonnull 3..2784 ASCII-digit file ID, in three-digit groups 000..899
         */
        public String getFileId() { return fileId; }

        /**
         * Returns whether this is the final segment; not proof that other segments exist.
         * @return whether this is the final segment; not proof that other segments exist
         */
        public boolean isLastSegment() { return lastSegment; }

        /**
         * Returns a defensive copy of the raw optional codewords.
         * @return a new array of at most 928 codewords in 0..928, without reassembly
         */
        public int[] getOptionalFields() { return optionalFields.clone(); }

        /**
         * Creates a reusable builder seeded with segment identity.
         *
         * <p>The last-segment flag defaults to false and optional fields to empty.
         * Setters retain arguments; build validates and snapshots arrays.
         * Builder/input reuse cannot change an earlier value.
         * @param segmentIndex the zero-based segment index, 0..99998
         * @param fileId the nonnull 3..2784 ASCII-digit file ID, in three-digit groups 000..899
         * @return a new builder
         */
        public static Builder builder(final int segmentIndex, final String fileId) {
            return new Builder(segmentIndex, fileId);
        }

        /**
         * Mutable construction state with validation and snapshots in {@link #build()}.
         */
        public static final class Builder {
            private int segmentIndex;
            private String fileId;
            private boolean lastSegment = false;
            private int[] optionalFields = new int[0];

            private Builder(final int segmentIndex, final String fileId) {
                this.segmentIndex = segmentIndex;
                this.fileId = fileId;
            }

            /**
             * Stores the zero-based segment index, 0..99998; validation occurs on build.
             * @param segmentIndex the zero-based segment index, 0..99998
             * @return this builder
             */
            public Builder segmentIndex(final int segmentIndex) {
                this.segmentIndex = segmentIndex;
                return this;
            }

            /**
             * Stores the nonnull 3..2784 ASCII-digit file ID, in three-digit groups 000..899;
             * validation occurs on build.
             * @param fileId identity of 3..2784 ASCII digits in groups 000..899
             * @return this builder
             */
            public Builder fileId(final String fileId) { this.fileId = fileId; return this; }

            /**
             * Stores whether this is the final segment; not proof that other segments exist;
             * validation occurs on build.
             * @param lastSegment final-segment flag, not proof of other segments
             * @return this builder
             */
            public Builder lastSegment(final boolean lastSegment) {
                this.lastSegment = lastSegment;
                return this;
            }

            /**
             * Stores the raw optional words; validation occurs on build.
             * @param optionalFields nonnull array of at most 928 codewords in 0..928
             * @return this builder
             */
            public Builder optionalFields(final int[] optionalFields) {
                this.optionalFields = optionalFields;
                return this;
            }

            /**
             * Validates properties and creates a new immutable snapshot.
             * @return a new independent immutable value
             * @throws IllegalArgumentException if property values are inconsistent
             */
            public MacroDetails build() {
                return new MacroDetails(segmentIndex, fileId, lastSegment, optionalFields);
            }
        }
    }

    private static final int[] MICRO_LAYOUTS = {
        11,1,7, 14,1,7, 17,1,7, 20,1,8, 24,1,8, 28,1,8,
        8,2,8, 11,2,9, 14,2,9, 17,2,10, 20,2,11, 23,2,13, 26,2,15,
        6,3,12, 8,3,14, 10,3,16, 12,3,18, 15,3,21, 20,3,26, 26,3,32,
        32,3,38, 38,3,44, 44,3,50, 4,4,8, 6,4,12, 8,4,14, 10,4,16,
        12,4,18, 15,4,21, 20,4,26, 26,4,32, 32,4,38, 38,4,44, 44,4,50
    };
    private final byte[] payloadBytes;
    private final boolean textAvailable;
    private final Variant variant;
    private final int rows;
    private final int columns;
    private final OptionalInt errorCorrectionLevel;
    private final int errorCorrectionCodewords;
    private final int correctedCodewords;
    private final OptionalInt eci;
    private final EciControl[] eciControls;
    private final boolean readerInitialization;
    private final Optional<MacroDetails> macroDetails;

    /**
     * Validates layout/controls and snapshots caller payload and ECI arrays.
     * @param payloadBytes nonnull exact bytes, at most 4096
     * @param textAvailable whether supported text is available
     * @param variant nonnull representation
     * @param rows logical row count
     * @param columns data-codeword column count
     * @param errorCorrectionLevel Full/Compact level 0..8, or empty for Micro
     * @param errorCorrectionCodewords parity count matching level or Micro catalog
     * @param correctedCodewords corrected count, no greater than parity
     * @param eci last charset assignment, or empty when absent
     * @param eciControls nonnull ordered controls, at most 928
     * @param readerInitialization reader-initialization flag
     * @param macroDetails optional immutable single-segment Macro metadata
     * @throws IllegalArgumentException if payload or metadata is invalid
     * @throws NullPointerException if any optional wrapper is null
     */
    private Pdf417Details(final byte[] payloadBytes, final boolean textAvailable, final Variant variant,
            final int rows, final int columns, final OptionalInt errorCorrectionLevel,
            final int errorCorrectionCodewords, final int correctedCodewords, final OptionalInt eci,
            final EciControl[] eciControls, final boolean readerInitialization,
            final Optional<MacroDetails> macroDetails) {
        this.errorCorrectionLevel = Objects.requireNonNull(errorCorrectionLevel);
        this.eci = Objects.requireNonNull(eci);
        this.macroDetails = Objects.requireNonNull(macroDetails);
        if (payloadBytes == null || payloadBytes.length > 4096
                || eciControls == null || eciControls.length > 928) throw invalid();
        this.payloadBytes = payloadBytes.clone();
        this.eciControls = eciControls.clone();
        this.textAvailable = textAvailable;
        this.variant = variant;
        this.rows = rows;
        this.columns = columns;
        this.errorCorrectionCodewords = errorCorrectionCodewords;
        this.correctedCodewords = correctedCodewords;
        this.readerInitialization = readerInitialization;
        validate();
    }

    /**
     * Adopts JNI's payload without copying while validating the counted wire packet.
     * @param payload exact bytes exclusively transferred here, never subsequently mutated by
     *     the callback
     * @param wire thirteen-word header followed by ECI triples and optional Macro words
     * @param fileId immutable Macro file ID, or null when absent
     * @throws IllegalArgumentException if packet or metadata is invalid
     */
    private Pdf417Details(final byte[] payload, final int[] wire, final String fileId) {
        if (payload == null || payload.length > 4096 || wire == null || wire.length < 13
                || wire[0] < 0 || wire[0] > 1 || wire[8] < 0 || wire[8] > 1
                || wire[10] < 0 || wire[10] > 1 || wire[11] < 0 || wire[11] > 928
                || wire[12] < 0 || wire[12] > 928
                || wire.length != 13 + 3 * wire[11] + wire[12]) throw invalid();
        this.payloadBytes = payload;
        this.textAvailable = wire[0] != 0;
        this.variant = Variant.fromNative(wire[1]);
        this.rows = wire[2];
        this.columns = wire[3];
        this.errorCorrectionLevel = OutputSupport.optionalInt(wire[4], -1);
        this.errorCorrectionCodewords = wire[5];
        this.correctedCodewords = wire[6];
        this.eci = OutputSupport.optionalInt(wire[7], -1);
        this.readerInitialization = wire[8] != 0;
        this.eciControls = new EciControl[wire[11]];
        for (int i = 0; i < eciControls.length; i++) {
            final int offset = 13 + 3 * i;
            eciControls[i] = new EciControl(wire[offset], wire[offset + 1], wire[offset + 2]);
        }
        if (wire[9] == -1) {
            if (wire[10] != 0 || wire[12] != 0 || fileId != null) throw invalid();
            this.macroDetails = Optional.empty();
        } else {
            this.macroDetails = Optional.of(new MacroDetails(wire[9], fileId, wire[10] != 0,
                    wire, 13 + 3 * wire[11], wire[12]));
        }
        validate();
    }

    /** Enforces layout, correction, ordered control and optional-metadata invariants. */
    private void validate() {
        boolean layout = false;
        if (variant == Variant.MICRO && !errorCorrectionLevel.isPresent()) {
            for (int i = 0; i < MICRO_LAYOUTS.length; i += 3)
                layout |= rows == MICRO_LAYOUTS[i] && columns == MICRO_LAYOUTS[i + 1]
                        && errorCorrectionCodewords == MICRO_LAYOUTS[i + 2];
        } else if ((variant == Variant.FULL || variant == Variant.COMPACT)
                && rows >= 3 && rows <= 90 && columns >= 1 && columns <= 30
                && errorCorrectionLevel.isPresent()) {
            final int level = errorCorrectionLevel.getAsInt();
            final int total = rows * columns;
            layout = level >= 0 && level <= 8 && errorCorrectionCodewords == (2 << level)
                    && total > errorCorrectionCodewords + 1 && total <= 928;
        }
        if (!layout || payloadBytes.length > 4096 || eciControls.length > 928
                || correctedCodewords < 0 || correctedCodewords > errorCorrectionCodewords)
            throw invalid();
        int nextOffset = payloadBytes.length;
        boolean foundCharset = false;
        for (int i = eciControls.length - 1; i >= 0; i--) {
            final EciControl control = eciControls[i];
            if (control == null || control.offset > nextOffset
                    || textAvailable && (control.control != 927
                        || control.assignment != 3 && control.assignment != 26))
                throw invalid();
            nextOffset = control.offset;
            if (!foundCharset && control.control == 927) {
                if (!eci.isPresent() || eci.getAsInt() != control.assignment) throw invalid();
                foundCharset = true;
            }
        }
        if (!foundCharset && eci.isPresent()) throw invalid();
    }

    private static IllegalArgumentException invalid() {
        return new IllegalArgumentException("invalid PDF417 metadata");
    }

    /**
     * Returns the nonnull exact decoded bytes, 0..4096 bytes; defensively copied.
     * @return the nonnull exact decoded bytes, 0..4096 bytes; defensively copied
     */
    @Override
    public byte[] getPayloadBytes() { return payloadBytes.clone(); }

    /** {@inheritDoc} */
    @Override
    public boolean isTextAvailable() { return textAvailable; }

    /**
     * Returns the nonnull Full, Compact or Micro representation.
     * @return the nonnull Full, Compact or Micro representation
     */
    public Variant getVariant() { return variant; }

    /**
     * Returns the selectable subtype derived from the observed representation.
     * @return Standard for Full or Compact, MicroPDF417 for Micro
     */
    public Pdf417Subtype getSubtype() {
        return variant == Variant.MICRO ? Pdf417Subtype.MICROPDF417 : Pdf417Subtype.STANDARD;
    }

    /**
     * Returns the logical rows, 3..90 for Full/Compact or a Micro catalog value.
     * @return the logical rows, 3..90 for Full/Compact or a Micro catalog value
     */
    public int getRows() { return rows; }

    /**
     * Returns the data-codeword columns: 1..30 for Full/Compact, 1..4 for Micro.
     * @return the data-codeword columns: 1..30 for Full/Compact, 1..4 for Micro
     */
    public int getColumns() { return columns; }

    /**
     * Returns the Full/Compact correction level, 0..8.
     * @return the correction level, or empty for Micro
     */
    public OptionalInt getErrorCorrectionLevel() { return errorCorrectionLevel; }

    /**
     * Returns the parity count: {@code 2 << level} for Full/Compact, exact catalog parity for
     * Micro.
     * @return the parity count: {@code 2 << level} for Full/Compact, exact catalog parity for
     *     Micro
     */
    public int getErrorCorrectionCodewords() { return errorCorrectionCodewords; }

    /**
     * Returns the corrected-codeword count, 0..errorCorrectionCodewords; not confidence.
     * @return the corrected-codeword count, 0..errorCorrectionCodewords; not confidence
     */
    public int getCorrectedCodewords() { return correctedCodewords; }

    /**
     * Returns the last charset-927 assignment, 0..899.
     * @return the assignment, or empty when there are no charset controls
     */
    public OptionalInt getEci() { return eci; }

    /**
     * Returns the nonnull encountered ECI controls, at most 928 in nondecreasing byte-offset
     * order; defensively copied.
     * @return the nonnull encountered ECI controls, at most 928 in nondecreasing byte-offset
     *     order; defensively copied
     */
    public EciControl[] getEciControls() { return eciControls.clone(); }

    /**
     * Returns whether the reader-initialization control was present.
     * @return whether the reader-initialization control was present
     */
    public boolean isReaderInitialization() { return readerInitialization; }

    /**
     * Returns the immutable single-segment Macro metadata.
     * @return the Macro metadata, or empty when absent
     */
    public Optional<MacroDetails> getMacroDetails() { return macroDetails; }

    /**
     * Creates a reusable builder seeded with exact payload, variant and dimensions.
     *
     * <p>{@code textAvailable} and {@code readerInitialization} default to false;
     * {@code errorCorrectionCodewords} and {@code correctedCodewords} to zero.
     * The ECI controls array and optional metadata default to empty. All properties remain
     * configurable. Full/Compact need an explicit valid correction level and parity; Micro
     * requires exact catalog parity and no correction level.
     * Supply the last charset-927 assignment whenever the ECI controls include one.
     *
     * <p>Setters retain arguments; each build validates and snapshots caller arrays once.
     * Reusing this builder or its inputs cannot change an earlier value.
     * @param payloadBytes the nonnull exact decoded bytes, 0..4096 bytes
     * @param variant the nonnull Full, Compact or Micro representation
     * @param rows the logical rows, 3..90 for Full/Compact or a Micro catalog value
     * @param columns the data-codeword columns: 1..30 for Full/Compact, 1..4 for Micro
     * @return a new builder
     */
    public static Builder builder(final byte[] payloadBytes, final Variant variant,
            final int rows, final int columns) {
        return new Builder(payloadBytes, variant, rows, columns);
    }

    /**
     * Mutable, call-confined construction state. Validation and defensive snapshots occur in
     * {@link #build()}.
     */
    public static final class Builder {
        static Pdf417Details fromNative(final byte[] payload, final int[] wire,
                final String fileId) {
            return new Pdf417Details(payload, wire, fileId);
        }

        private byte[] payloadBytes;
        private boolean textAvailable = false;
        private Variant variant;
        private int rows;
        private int columns;
        private OptionalInt errorCorrectionLevel = OptionalInt.empty();
        private int errorCorrectionCodewords = 0;
        private int correctedCodewords = 0;
        private OptionalInt eci = OptionalInt.empty();
        private EciControl[] eciControls = new EciControl[0];
        private boolean readerInitialization = false;
        private Optional<MacroDetails> macroDetails = Optional.empty();

        private Builder(final byte[] payloadBytes, final Variant variant, final int rows, final int columns) {
            this.payloadBytes = payloadBytes;
            this.variant = variant;
            this.rows = rows;
            this.columns = columns;
        }

        /**
         * Stores the nonnull exact decoded bytes, 0..4096 bytes; validation occurs on build.
         * @param payloadBytes the nonnull exact decoded bytes, 0..4096 bytes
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
         * Stores the nonnull Full, Compact or Micro representation; validation occurs on build.
         * @param variant the nonnull Full, Compact or Micro representation
         * @return this builder
         */
        public Builder variant(final Variant variant) { this.variant = variant; return this; }

        /**
         * Stores the logical rows, 3..90 for Full/Compact or a Micro catalog value; validation
         * occurs on build.
         * @param rows the logical rows, 3..90 for Full/Compact or a Micro catalog value
         * @return this builder
         */
        public Builder rows(final int rows) { this.rows = rows; return this; }

        /**
         * Stores the data-codeword columns: 1..30 for Full/Compact, 1..4 for Micro; validation
         * occurs on build.
         * @param columns the data-codeword columns: 1..30 for Full/Compact, 1..4 for Micro
         * @return this builder
         */
        public Builder columns(final int columns) { this.columns = columns; return this; }

        /**
         * Stores the correction level; validation occurs on build.
         * @param errorCorrectionLevel correction level 0..8 for Full/Compact, or empty for Micro
         * @return this builder
         */
        public Builder errorCorrectionLevel(final OptionalInt errorCorrectionLevel) {
            this.errorCorrectionLevel = errorCorrectionLevel;
            return this;
        }

        /**
         * Sets a present error correction level.
         * @param errorCorrectionLevel present value
         * @return this builder
         */
        public Builder errorCorrectionLevel(final int errorCorrectionLevel) {
            return errorCorrectionLevel(OptionalInt.of(errorCorrectionLevel));
        }

        /**
         * Stores the parity count: {@code 2 << level} for Full/Compact, exact catalog parity for
         * Micro; validation occurs on build.
         * @param errorCorrectionCodewords the parity count: {@code 2 << level} for Full/Compact,
         *     exact catalog parity for Micro
         * @return this builder
         */
        public Builder errorCorrectionCodewords(final int errorCorrectionCodewords) { this.errorCorrectionCodewords = errorCorrectionCodewords; return this; }

        /**
         * Stores the corrected-codeword count, 0..errorCorrectionCodewords; not confidence;
         * validation occurs on build.
         * @param correctedCodewords the corrected-codeword count, 0..errorCorrectionCodewords; not
         *     confidence
         * @return this builder
         */
        public Builder correctedCodewords(final int correctedCodewords) { this.correctedCodewords = correctedCodewords; return this; }

        /**
         * Stores the last charset-927 assignment; validation occurs on build.
         * @param eci assignment 0..899, or empty when there are no charset controls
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
         * Stores the nonnull encountered ECI controls, at most 928 in nondecreasing byte-offset
         * order; validation occurs on build.
         * @param eciControls the nonnull encountered ECI controls, at most 928 in nondecreasing
         *     byte-offset order
         * @return this builder
         */
        public Builder eciControls(final EciControl[] eciControls) { this.eciControls = eciControls; return this; }

        /**
         * Stores whether the reader-initialization control was present; validation occurs on
         * build.
         * @param readerInitialization whether the reader-initialization control was present
         * @return this builder
         */
        public Builder readerInitialization(final boolean readerInitialization) { this.readerInitialization = readerInitialization; return this; }

        /**
         * Stores the immutable single-segment Macro metadata; validation occurs on build.
         * @param macroDetails optional Macro metadata, empty when absent
         * @return this builder
         */
        public Builder macroDetails(final Optional<MacroDetails> macroDetails) {
            this.macroDetails = macroDetails;
            return this;
        }

        /**
         * Sets a present macro details.
         * @param macroDetails nonnull present value
         * @return this builder
         * @throws NullPointerException if the value is null
         */
        public Builder macroDetails(final MacroDetails macroDetails) {
            return macroDetails(Optional.of(macroDetails));
        }

        /**
         * Validates properties and creates a new immutable snapshot.
         * @return a new independent immutable value
         * @throws IllegalArgumentException if property values are inconsistent
         * @throws NullPointerException if any optional wrapper is null
         */
        public Pdf417Details build() {
            return new Pdf417Details(payloadBytes, textAvailable, variant, rows, columns,
                    errorCorrectionLevel, errorCorrectionCodewords, correctedCodewords, eci,
                    eciControls, readerInitialization, macroDetails);
        }
    }
}
