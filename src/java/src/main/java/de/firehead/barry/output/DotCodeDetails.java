// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.output;

import de.firehead.barry.output.AztecDetails.EciControl;
import java.nio.ByteBuffer;
import java.nio.CharBuffer;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.CharsetDecoder;
import java.nio.charset.StandardCharsets;
import java.util.Objects;
import java.util.Optional;
import java.util.OptionalInt;

/**
 * Immutable AIM DotCode evidence with exact scanner bytes, including any decoded macro envelope.
 *
 * <p>Text uses ASCII by default, Latin-1 for ECI 3 and strict UTF-8 for ECI 26. An unsupported
 * assignment only affects text if its segment is nonempty. Append parts are not reassembled,
 * and reader programming is reported as evidence, not executed.
 * Scanner results orient the lattice as odd rows and even columns.
 * GS1, reader programming and macro mode are mutually exclusive.
 */
public final class DotCodeDetails implements ExactPayloadDetails {
    private static final int MAX_BYTES = 3685;
    private static final int MAX_ECI = 735;
    private static final int MAX_ECI_ASSIGNMENT = 811799;
    private static final int HEADER = 11;
    private static final int ASCII = -1;
    private static final int LATIN1 = 3;
    private static final int UTF8 = 26;
    private static final EciControl[] NO_ECI = new EciControl[0];

    private final byte[] payloadBytes;
    private final boolean textAvailable;
    private final int rows;
    private final int columns;
    private final int mask;
    private final int correctedCodewords;
    private final boolean gs1;
    private final boolean readerProgramming;
    private final Optional<String> macroFormat;
    private final EciControl[] eciControls;
    private final OptionalInt sequenceIndex;
    private final OptionalInt sequenceCount;

    // JNI transfers exclusive arrays. NativeOutput subsequently validates the common text.
    private DotCodeDetails(final byte[] payload, final int[] wire) {
        this(payload, flag(wire, 0), wire[1], wire[2], wire[3], wire[4], flag(wire, 5),
                flag(wire, 6), macro(wire), controls(wire), OutputSupport.optionalInt(wire[9], 0),
                OutputSupport.optionalInt(wire[10], 0));
    }

    private DotCodeDetails(final byte[] payloadBytes, final boolean textAvailable,
            final int rows, final int columns, final int mask, final int correctedCodewords,
            final boolean gs1, final boolean readerProgramming, final Optional<String> macroFormat,
            final EciControl[] eciControls, final OptionalInt sequenceIndex,
            final OptionalInt sequenceCount) {
        this.payloadBytes = Objects.requireNonNull(payloadBytes);
        this.eciControls = Objects.requireNonNull(eciControls);
        this.macroFormat = Objects.requireNonNull(macroFormat);
        this.sequenceIndex = Objects.requireNonNull(sequenceIndex);
        this.sequenceCount = Objects.requireNonNull(sequenceCount);
        if (rows < 5 || rows > 200 || columns < 5 || columns > 200 || (rows + columns) % 2 == 0
                || mask < 0 || mask > 3 || payloadBytes.length > MAX_BYTES
                || eciControls.length > MAX_ECI) throw invalid();
        final int words = (rows * columns / 2 - 2) / 9;
        if (words < 4) throw invalid();
        // Invert d + floor(d/2) <= words - 3 for the largest legal data word count d.
        final int dataWords = (2 * (words - 3) + 1) / 3;
        if (correctedCodewords < 0 || correctedCodewords > 3 + dataWords / 2) throw invalid();
        if (sequenceIndex.isPresent() != sequenceCount.isPresent()) throw invalid();
        if (sequenceCount.isPresent()) {
            final int count = sequenceCount.getAsInt();
            final int index = sequenceIndex.getAsInt();
            if (count < 2 || count > 35 || index < 1 || index > count) throw invalid();
        }
        if ((gs1 && readerProgramming) || ((gs1 || readerProgramming) && macroFormat.isPresent()))
            throw invalid();
        if (macroFormat.isPresent()) {
            final String format = macroFormat.get();
            if (format.length() != 2 || !OutputSupport.isAsciiDigit(format.charAt(0))
                    || !OutputSupport.isAsciiDigit(format.charAt(1)) || payloadBytes.length < 7
                    || payloadBytes[0] != '[' || payloadBytes[1] != ')' || payloadBytes[2] != '>'
                    || payloadBytes[3] != 0x1e || payloadBytes[4] != format.charAt(0)
                    || payloadBytes[5] != format.charAt(1)
                    || payloadBytes[payloadBytes.length - 1] != 0x04) throw invalid();
        }
        int previous = 0;
        for (final EciControl control : eciControls) {
            if (control == null || control.getOffset() < previous
                    || control.getOffset() > payloadBytes.length
                    || control.getAssignment() > MAX_ECI_ASSIGNMENT) throw invalid();
            previous = control.getOffset();
        }
        this.textAvailable = textAvailable;
        this.rows = rows;
        this.columns = columns;
        this.mask = mask;
        this.correctedCodewords = correctedCodewords;
        this.gs1 = gs1;
        this.readerProgramming = readerProgramming;
    }

    private static IllegalArgumentException invalid() {
        return new IllegalArgumentException("invalid barcode evidence");
    }

    private static boolean flag(final int[] wire, final int index) {
        if (wire == null || wire.length < HEADER || (wire[index] != 0 && wire[index] != 1))
            throw invalid();
        return wire[index] == 1;
    }

    private static Optional<String> macro(final int[] wire) {
        if (wire[7] == 0 && wire[8] == 0) return Optional.empty();
        if (!OutputSupport.isAsciiDigit(wire[7]) || !OutputSupport.isAsciiDigit(wire[8]))
            throw invalid();
        return Optional.of(new String(new char[] {(char) wire[7], (char) wire[8]}));
    }

    private static EciControl[] controls(final int[] wire) {
        final int count = (wire.length - HEADER) / 2;
        if (count > MAX_ECI || wire.length != HEADER + 2 * count) throw invalid();
        if (count == 0) return NO_ECI;
        final EciControl[] controls = new EciControl[count];
        for (int i = 0; i < count; i++) {
            controls[i] = EciControl.Builder.fromNative(wire[HEADER + 2 * i], wire[HEADER + 2 * i + 1]);
        }
        return controls;
    }

    // Validate the native/caller presentation without rebuilding a second complete String.
    void validateText(final Optional<String> expected) {
        final boolean compare = expected.isPresent();
        final String text = expected.orElse("");
        int position = 0;
        int start = 0;
        int assignment = ASCII;
        boolean available = true;
        Optional<CharsetDecoder> utf8 = Optional.empty();
        for (int i = 0; i <= eciControls.length; i++) {
            final boolean last = i == eciControls.length;
            final int end = last ? payloadBytes.length : eciControls[i].getOffset();
            if (start != end) {
                if (assignment == ASCII || assignment == LATIN1) {
                    if (compare || assignment == ASCII) {
                        for (int j = start; j < end; j++) {
                            final int value = payloadBytes[j] & 255;
                            if (assignment == ASCII && value >= 128) {
                                available = false;
                                break;
                            }
                            if (compare && (position >= text.length()
                                    || text.charAt(position++) != value)) throw invalid();
                        }
                    }
                } else if (assignment == UTF8) {
                    if (!utf8.isPresent()) utf8 = Optional.of(StandardCharsets.UTF_8.newDecoder());
                    try {
                        final CharBuffer characters = utf8.get().decode(
                                ByteBuffer.wrap(payloadBytes, start, end - start));
                        if (compare) {
                            while (characters.hasRemaining()) {
                                if (position >= text.length()
                                        || text.charAt(position++) != characters.get()) throw invalid();
                            }
                        }
                    } catch (final CharacterCodingException malformed) {
                        available = false;
                    }
                } else {
                    available = false;
                }
                if (!available) break;
            }
            if (!last) assignment = eciControls[i].getAssignment();
            start = end;
        }
        if (available != textAvailable || (compare && position != text.length())) throw invalid();
    }

    /**
     * Returns a defensive copy of the original scanner bytes, even for available text.
     * @return exact message bytes with controls retained only where transmitted as data
     */
    @Override
    public byte[] getPayloadBytes() { return payloadBytes.clone(); }

    /** {@inheritDoc} */
    @Override public boolean isTextAvailable() { return textAvailable; }

    /**
     * Returns the number of logical rows in the oriented symbol.
     * @return row count, 5 through 200, of opposite parity to the column count
     */
    public int getRows() { return rows; }

    /**
     * Returns the number of logical columns in the oriented symbol.
     * @return column count, 5 through 200, of opposite parity to the row count
     */
    public int getColumns() { return columns; }

    /**
     * Returns the decoded arithmetic mask, independently of corner priming.
     * @return mask index, 0 through 3
     */
    public int getMask() { return mask; }

    /**
     * Returns the number of corrected codewords, bounded by the grid's parity capacity.
     * @return nonnegative number of corrections
     */
    public int getCorrectedCodewords() { return correctedCodewords; }

    /**
     * Reports whether this symbol contains GS1 scanner data.
     * @return whether the GS1 indicator was present
     */
    public boolean isGs1() { return gs1; }

    /**
     * Reports the reader-programming indicator without acting on it.
     * @return whether the reader-programming indicator was present
     */
    public boolean isReaderProgramming() { return readerProgramming; }

    /**
     * Returns the decoded macro identifier without normalizing leading zeroes.
     * @return two ASCII digits if a macro is present, otherwise an empty optional
     */
    public Optional<String> getMacroFormat() { return macroFormat; }

    /**
     * Returns a defensive copy of the ordered ECI transitions.
     * @return ECI controls in transmitted order, with nondecreasing payload byte offsets
     */
    public EciControl[] getEciControls() { return eciControls.clone(); }

    /**
     * Returns the position of this structured-append part.
     * @return one-based index when present, otherwise an empty optional
     */
    public OptionalInt getSequenceIndex() { return sequenceIndex; }

    /**
     * Returns the total number of structured-append parts.
     * @return count from 2 through 35 when present, otherwise an empty optional
     */
    public OptionalInt getSequenceCount() { return sequenceCount; }

    /**
     * Creates a reusable builder with a fixed byte source and symbol grid.
     *
     * <p>Text defaults to available; corrections default to zero, flags to false and controls
     * to absent. Setters retain arguments until build; each build snapshots arrays once, so later
     * mutations and builder reuse cannot affect earlier values.
     * @param payloadBytes nonnull exact scanner bytes, up to 3685 bytes
     * @param rows logical grid rows, 5 through 200
     * @param columns logical grid columns, 5 through 200, of opposite parity to rows
     * @param mask decoded arithmetic mask, 0 through 3
     * @return a new builder with validation on build
     */
    public static Builder builder(final byte[] payloadBytes, final int rows, final int columns,
            final int mask) {
        return new Builder(payloadBytes, rows, columns, mask);
    }

    /** Mutable construction state for independent validated {@link DotCodeDetails} values. */
    public static final class Builder {
        static DotCodeDetails fromNative(final byte[] payload, final int[] wire) {
            return new DotCodeDetails(payload, wire);
        }


        private final byte[] payloadBytes;
        private final int rows;
        private final int columns;
        private final int mask;
        private boolean textAvailable = true;
        private int correctedCodewords;
        private boolean gs1;
        private boolean readerProgramming;
        private Optional<String> macroFormat = Optional.empty();
        private EciControl[] eciControls = new EciControl[0];
        private OptionalInt sequenceIndex = OptionalInt.empty();
        private OptionalInt sequenceCount = OptionalInt.empty();

        private Builder(final byte[] payloadBytes, final int rows, final int columns,
                final int mask) {
            this.payloadBytes = payloadBytes;
            this.rows = rows;
            this.columns = columns;
            this.mask = mask;
        }

        /**
         * Sets whether the exact bytes yield strictly interpretable text.
         * @param value whether every nonempty segment has an unambiguous interpretation
         * @return this builder
         */
        public Builder textAvailable(final boolean value) { textAvailable = value; return this; }

        /**
         * Sets the number of corrections.
         * @param value nonnegative correction count within the grid's parity capacity
         * @return this builder
         */
        public Builder correctedCodewords(final int value) { correctedCodewords = value; return this; }

        /**
         * Sets the GS1 indicator.
         * @param value whether the GS1 indicator was present
         * @return this builder
         */
        public Builder gs1(final boolean value) { gs1 = value; return this; }

        /**
         * Sets the reader-programming indicator.
         * @param value whether the reader-programming indicator was present
         * @return this builder
         */
        public Builder readerProgramming(final boolean value) { readerProgramming = value; return this; }

        /**
         * Sets the transmitted macro identifier.
         * @param value nonnull optional two-digit ASCII identifier
         * @return this builder
         */
        public Builder macroFormat(final Optional<String> value) { macroFormat = value; return this; }

        /**
         * Sets a present macro format.
         * @param macroFormat nonnull present value
         * @return this builder
         * @throws NullPointerException if the value is null
         */
        public Builder macroFormat(final String macroFormat) {
            return macroFormat(Optional.of(macroFormat));
        }

        /**
         * Sets the ordered ECI transitions with nondecreasing payload byte offsets.
         * @param value nonnull array of up to 735 controls, assignments 0 through 811799
         * @return this builder
         */
        public Builder eciControls(final EciControl[] value) { eciControls = value; return this; }

        /**
         * Sets the structured-append position.
         * @param value nonnull optional one-based part index
         * @return this builder
         */
        public Builder sequenceIndex(final OptionalInt value) { sequenceIndex = value; return this; }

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
         * @param value nonnull optional part count, 2 through 35 if present
         * @return this builder
         */
        public Builder sequenceCount(final OptionalInt value) { sequenceCount = value; return this; }

        /**
         * Sets a present sequence count.
         * @param sequenceCount present value
         * @return this builder
         */
        public Builder sequenceCount(final int sequenceCount) {
            return sequenceCount(OptionalInt.of(sequenceCount));
        }

        /**
         * Validates metadata and text availability, snapshotting the array inputs.
         * @return a new immutable value
         * @throws IllegalArgumentException if dimensions, controls or text availability are invalid
         * @throws NullPointerException if a required input or optional wrapper is null
         */
        public DotCodeDetails build() {
            final DotCodeDetails details = new DotCodeDetails(payloadBytes.clone(), textAvailable,
                    rows, columns, mask, correctedCodewords, gs1, readerProgramming, macroFormat,
                    eciControls.clone(), sequenceIndex, sequenceCount);
            details.validateText(Optional.empty());
            return details;
        }
    }
}
