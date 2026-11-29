// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.output;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.List;
import java.util.Objects;
import java.util.OptionalInt;

/**
 * Immutable GS1 DataBar primary and Composite evidence. The required barcode text contains the
 * ordinary scanner data, including transmitted ASCII group separators, with no display escaping.
 * Primary and ordinary supplementary data are byte ranges of that same text. Any additional
 * transmissions instead retain their identifiers and exact bytes separately.
 */
public final class DataBarDetails implements BarcodeDetails {
    /** Observable physical layout of the primary component. */
    public enum Layout {
        /** Single-row DataBar-14; the print-height intent cannot be distinguished. */
        OMNIDIRECTIONAL_OR_TRUNCATED,
        /** Two-row DataBar-14 with the stacked separator. */
        STACKED,
        /** Two-row DataBar-14 with the omnidirectional separator. */
        STACKED_OMNIDIRECTIONAL,
        /** Single-row DataBar Limited. */
        LIMITED,
        /** Single-row DataBar Expanded. */
        EXPANDED,
        /** Multiple DataBar Expanded rows. */
        EXPANDED_STACKED,
        /** Two DataBar-14 rows with no uniquely resolved separator type. */
        STACKED_UNSPECIFIED
    }

    /** Whether the primary is linked and which upper component was verified, if any. */
    public enum Linkage {
        /** Verified primary without linkage. */
        STANDALONE,
        /** Verified linked primary whose upper component was not read or could not be verified. */
        LINKED_UNREAD,
        /** Verified linked CC-A upper component. */
        CC_A,
        /** Verified linked CC-B upper component. */
        CC_B
    }

    /** A separately transmitted symbol-separator or binary-escape packet. */
    public static final class Packet {
        private final String identifier;
        private final byte[] bytes;

        /**
         * Creates an independent snapshot of a counted transmission.
         * @param identifier {@code ]e1} for element data, or {@code ]e2} for binary escape
         * @param bytes exact bytes; {@code ]e1} starts with two AI digits and an ASCII/GS value
         * @throws IllegalArgumentException if the identifier or bytes are invalid or exceed 384
         *     bytes
         * @throws NullPointerException if bytes are null
         */
        private Packet(final String identifier, final byte[] bytes) {
            this(identifier, bytes, 0, bytes.length);
        }

        private Packet(final String identifier, final byte[] bytes, final int start, final int end) {
            if (end - start > MAX_PACKET_BYTES || !("]e2".equals(identifier)
                    || "]e1".equals(identifier) && validElementPacket(bytes, start, end))) {
                throw invalidEvidence();
            }
            this.identifier = identifier;
            this.bytes = Arrays.copyOfRange(bytes, start, end);
        }

        /**
         * Returns the separate symbology identifier, {@code ]e1} or {@code ]e2}.
         * @return the nonnull identifier
         */
        public String getIdentifier() { return identifier; }

        /**
         * Copies the exact packet bytes, which need not be UTF-8.
         * @return an independent byte array
         */
        public byte[] getBytes() { return bytes.clone(); }

        /**
         * Creates a builder seeded with the packet data.
         * @param identifier counted packet identifier
         * @param bytes exact packet bytes, copied on build
         * @return a new builder
         */
        public static Builder builder(final String identifier, final byte[] bytes) {
            return new Builder(identifier, bytes);
        }

        /** Mutable, call-confined construction state. */
        public static final class Builder {
            private String identifier;
            private byte[] bytes;

            private Builder(final String identifier, final byte[] bytes) {
                this.identifier = identifier;
                this.bytes = bytes;
            }

            /**
             * Sets the counted packet identifier.
             * @param identifier counted packet identifier
             * @return this builder
             */
            public Builder identifier(final String identifier) {
                this.identifier = identifier;
                return this;
            }

            /**
             * Sets the exact packet bytes.
             * @param bytes exact packet bytes, copied on build
             * @return this builder
             */
            public Builder bytes(final byte[] bytes) {
                this.bytes = bytes;
                return this;
            }

            /**
             * Validates and constructs an immutable snapshot.
             * @return an independent value
             * @throws IllegalArgumentException if the supplied evidence is invalid
             */
            public Packet build() { return new Packet(identifier, bytes); }
        }
    }

    private static final int MAX_PACKETS = 54;
    private static final int MAX_PACKET_BYTES = 384;
    private static final int HEADER_WORDS = 5;
    private static final int SPAN_WORDS = 3;
    private static final Layout[] LAYOUTS = Layout.values();
    private static final Linkage[] LINKAGES = Linkage.values();

    private final Layout layout;
    private final int dataRows;
    private final Linkage linkage;
    private final int primaryLength;
    private final OptionalInt secondaryOffset;
    private final List<Packet> extraPackets;
    private final int votes;
    private final int scanlines;

    private DataBarDetails(final int votes, final int scanlines, final int[] wire, final byte[] bytes) {
        this(layoutFromWire(wire), wire[1], linkageFromWire(wire), wire[3],
                OutputSupport.optionalInt(wire[4], 0), packetsFromWire(wire, bytes), votes, scanlines);
    }

    private DataBarDetails(final Layout layout, final int dataRows, final Linkage linkage,
            final int primaryLength, final OptionalInt secondaryOffset, final List<Packet> packets,
            final int votes, final int scanlines) {
        Objects.requireNonNull(secondaryOffset);
        final boolean expanded = layout == Layout.EXPANDED || layout == Layout.EXPANDED_STACKED;
        if (linkage == null || !validRows(layout, dataRows) || votes < 2 || votes > scanlines
                || scanlines > 21 || !OutputSupport.validDataBarTextLength(primaryLength)
                || !expanded && primaryLength != 16 || packets.size() > MAX_PACKETS) {
            throw invalidEvidence();
        }
        final boolean complete = linkage == Linkage.CC_A || linkage == Linkage.CC_B;
        if (complete != secondaryOffset.isPresent() || !complete && !packets.isEmpty())
            throw invalidEvidence();
        if (complete) {
            final int offset = secondaryOffset.getAsInt();
            if (offset < primaryLength || offset > primaryLength + 1
                    || !OutputSupport.validDataBarTextLength(offset)) {
                throw invalidEvidence();
            }
        }
        int totalBytes = 0;
        for (int i = 0; i < packets.size(); i++) {
            final Packet packet = packets.get(i);
            totalBytes += packet.bytes.length;
            if (totalBytes > MAX_PACKET_BYTES || "]e2".equals(packet.identifier)
                    && (linkage != Linkage.CC_B || i != packets.size() - 1)) {
                throw invalidEvidence();
            }
        }
        this.layout = layout;
        this.dataRows = dataRows;
        this.linkage = linkage;
        this.primaryLength = primaryLength;
        this.secondaryOffset = secondaryOffset;
        this.extraPackets = packets;
        this.votes = votes;
        this.scanlines = scanlines;
    }

    private static Layout layoutFromWire(final int[] wire) {
        if (wire.length < HEADER_WORDS || wire[0] < 1 || wire[0] > LAYOUTS.length)
            throw invalidEvidence();
        return LAYOUTS[wire[0] - 1];
    }

    private static Linkage linkageFromWire(final int[] wire) {
        if (wire[2] < 0 || wire[2] >= LINKAGES.length) throw invalidEvidence();
        return LINKAGES[wire[2]];
    }

    private static List<Packet> packetsFromWire(final int[] wire, final byte[] bytes) {
        final int words = wire.length - HEADER_WORDS;
        final int count = words / SPAN_WORDS;
        if (words % SPAN_WORDS != 0 || count > MAX_PACKETS || bytes.length > MAX_PACKET_BYTES)
            throw invalidEvidence();
        if (count == 0) {
            if (bytes.length != 0) throw invalidEvidence();
            return Collections.emptyList();
        }
        final List<Packet> packets = new ArrayList<Packet>(count);
        int end = 0;
        for (int i = HEADER_WORDS; i < wire.length; i += SPAN_WORDS) {
            final int id = wire[i];
            final int start = wire[i + 1];
            final int length = wire[i + 2];
            if ((id != 1 && id != 2) || start != end || length < 0 || length > bytes.length - start)
                throw invalidEvidence();
            end = start + length;
            packets.add(new Packet(id == 1 ? "]e1" : "]e2", bytes, start, end));
        }
        if (end != bytes.length) throw invalidEvidence();
        return Collections.unmodifiableList(packets);
    }

    private static boolean validRows(final Layout layout, final int rows) {
        if (layout == null) return false;
        switch (layout) {
            case OMNIDIRECTIONAL_OR_TRUNCATED: case LIMITED: case EXPANDED: return rows == 1;
            case STACKED: case STACKED_OMNIDIRECTIONAL: case STACKED_UNSPECIFIED: return rows == 2;
            case EXPANDED_STACKED: return rows >= 2 && rows <= 11;
            default: throw new AssertionError(layout);
        }
    }

    private static boolean validElementPacket(final byte[] bytes, final int start, final int end) {
        if (end - start < 3 || !OutputSupport.isAsciiDigit(bytes[start])
                || !OutputSupport.isAsciiDigit(bytes[start + 1])) return false;
        int previous = 0;
        for (int i = start; i < end; i++) {
            final int value = bytes[i];
            if (!OutputSupport.validDataBarCharacter(value, previous)) return false;
            previous = value;
        }
        return previous != 0x1d;
    }

    /** Validates the common text and both counted ranges, without reconstructing their bytes. */
    void validateText(final String text) {
        if (primaryLength > text.length() || !OutputSupport.validDataBarElement(text, 0, primaryLength))
            throw invalidEvidence();
        if (layout != Layout.EXPANDED && layout != Layout.EXPANDED_STACKED) {
            if (!text.startsWith("01") || layout == Layout.LIMITED && text.charAt(2) > '1')
                throw invalidEvidence();
            int checksum = 0;
            for (int i = 2; i < primaryLength; i++) {
                final char c = text.charAt(i);
                if (!OutputSupport.isAsciiDigit(c)) throw invalidEvidence();
                checksum += (c - '0') * (i % 2 == 0 ? 3 : 1);
            }
            if (checksum % 10 != 0) throw invalidEvidence();
        }
        if (!secondaryOffset.isPresent()) {
            if (text.length() != primaryLength) throw invalidEvidence();
            return;
        }
        final int offset = secondaryOffset.getAsInt();
        if (offset < text.length()) {
            final boolean joinGs = OutputSupport.dataBarJoinNeedsGs(text, primaryLength);
            if (offset != primaryLength + (joinGs ? 1 : 0)
                    || joinGs && text.charAt(primaryLength) != 0x1d
                    || !OutputSupport.validDataBarText(text, offset, text.length())) {
                throw invalidEvidence();
            }
        } else if (offset != primaryLength || offset != text.length() || extraPackets.isEmpty()) {
            throw invalidEvidence();
        }
    }

    private static IllegalArgumentException invalidEvidence() {
        return new IllegalArgumentException("invalid DataBar evidence");
    }

    /**
     * Returns the observed primary layout, not the intended print height.
     * @return the nonnull physical primary layout
     */
    public Layout getLayout() { return layout; }

    /**
     * Returns the number of primary data rows, excluding separators and upper component rows.
     * @return the primary row count, 1..11 depending on layout
     */
    public int getDataRows() { return dataRows; }

    /**
     * Returns the verified linkage state, independently of scan completion.
     * @return the nonnull linkage state
     */
    public Linkage getLinkage() { return linkage; }

    /**
     * Returns the count of bytes in the verified primary prefix of {@link Barcode#getText()}.
     * @return the positive primary length in ASCII bytes
     */
    public int getPrimaryLength() { return primaryLength; }

    /**
     * Returns the byte offset of the first ordinary supplementary segment after any join GS.
     * An offset equal to the text size means a verified empty segment before separate packets.
     * @return the supplementary byte offset for CC-A or CC-B, or an empty optional otherwise
     */
    public OptionalInt getSecondaryOffset() { return secondaryOffset; }

    /**
     * Returns an immutable, ordered snapshot of additional counted transmissions.
     * @return the nonnull list, possibly empty; packet byte getters return independent copies
     */
    public List<Packet> getExtraPackets() { return extraPackets; }

    /**
     * Returns the agreeing primary profiles, or complete primary row sets for stacked layouts.
     * @return the physical vote count, 2..scanlines
     */
    public int getVotes() { return votes; }

    /**
     * Returns the number of tested primary profiles or complete primary row sets.
     * @return the tested sample count, votes..21
     */
    public int getScanlines() { return scanlines; }

    /** {@inheritDoc} */
    @Override
    public boolean isTextAvailable() { return true; }

    /**
     * Starts a builder with fixed primary metadata. The optional secondary offset defaults to
     * absent; packets default to an empty list and physical evidence to two votes in two samples.
     * Validation occurs on build; use {@link Barcode.Builder#text} to provide the required text.
     * @param layout observed primary layout
     * @param dataRows primary data rows, excluding separators and upper component rows
     * @param linkage verified linkage state
     * @param primaryLength byte length of the verified primary prefix
     * @return a new reusable builder
     */
    public static Builder builder(final Layout layout, final int dataRows, final Linkage linkage,
            final int primaryLength) {
        return new Builder(layout, dataRows, linkage, primaryLength);
    }

    /** Mutable construction state for independent, validated {@link DataBarDetails} values. */
    public static final class Builder {
        static DataBarDetails fromNative(final int votes, final int scanlines, final int[] wire,
                final byte[] bytes) {
            return new DataBarDetails(votes, scanlines, wire, bytes);
        }


        private final Layout layout;
        private final int dataRows;
        private final Linkage linkage;
        private final int primaryLength;
        private OptionalInt secondaryOffset = OptionalInt.empty();
        private List<Packet> extraPackets = Collections.emptyList();
        private int votes = 2;
        private int scanlines = 2;

        private Builder(final Layout layout, final int dataRows, final Linkage linkage,
                final int primaryLength) {
            this.layout = layout;
            this.dataRows = dataRows;
            this.linkage = linkage;
            this.primaryLength = primaryLength;
        }

        /**
         * Stores the optional byte offset; only a verified CC-A or CC-B requires it.
         * @param secondaryOffset nonnull optional offset to ordinary supplementary text
         * @return this builder
         */
        public Builder secondaryOffset(final OptionalInt secondaryOffset) {
            this.secondaryOffset = secondaryOffset;
            return this;
        }

        /**
         * Sets a present secondary offset.
         * @param secondaryOffset present value
         * @return this builder
         */
        public Builder secondaryOffset(final int secondaryOffset) {
            return secondaryOffset(OptionalInt.of(secondaryOffset));
        }

        /**
         * Stores a list to snapshot on each build. Only CC-A or CC-B can have extra packets.
         * @param extraPackets nonnull ordered list of nonnull immutable packets
         * @return this builder
         */
        public Builder extraPackets(final List<Packet> extraPackets) {
            this.extraPackets = extraPackets;
            return this;
        }

        /**
         * Stores the physical vote count without counting upper rows, corrections or thresholds.
         * @param votes agreeing primary samples, at least two and no greater than scanlines
         * @return this builder
         */
        public Builder votes(final int votes) { this.votes = votes; return this; }

        /**
         * Stores the number of tested primary samples.
         * @param scanlines tested primary samples, at most 21 and no fewer than votes
         * @return this builder
         */
        public Builder scanlines(final int scanlines) { this.scanlines = scanlines; return this; }

        /**
         * Validates the metadata and snapshots the extra-packet list. Text ranges are checked
         * against the actual text when building a barcode; reusing this builder cannot mutate an
         * earlier value.
         * @return new immutable primary and Composite evidence
         * @throws IllegalArgumentException for invalid evidence or more than 54 packets or 384
         *     packed bytes
         * @throws NullPointerException if the optional, list or a packet entry is null
         */
        public DataBarDetails build() {
            if (extraPackets.size() > MAX_PACKETS) throw invalidEvidence();
            final List<Packet> packets = extraPackets.isEmpty() ? Collections.emptyList()
                    : OutputSupport.immutableCopy(extraPackets);
            return new DataBarDetails(layout, dataRows, linkage, primaryLength, secondaryOffset,
                    packets, votes, scanlines);
        }
    }
}
