// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.output;

import java.util.Objects;

/**
 * Immutable Han Xin interoperability-profile evidence. Exact bytes survive unavailable text;
 * ECI controls mark byte offsets without rewriting those bytes.
 */
public final class HanXinDetails implements ExactPayloadDetails {
    private static final int MAX_PAYLOAD = 7827;
    private static final int MAX_ECI = 2176;
    private static final int HEADER = 6;

    // github.com/zint/zint/blob/4896136bdbebb1a0908a5cc419513efa5bf4bf70/backend/hanxin.h#L40-L97
    // hx_total_codewords and hx_data_codewords.
    // Their difference bounds the number of changed payload-block codewords with erasures.
    private static final short[] TOTAL_WORDS = {
        25, 37, 50, 54, 69, 84, 100, 117, 136, 155, 161, 181,
        203, 225, 249, 273, 299, 325, 353, 381, 411, 422, 453, 485,
        518, 552, 587, 623, 660, 698, 737, 754, 794, 836, 878, 922,
        966, 1011, 1058, 1105, 1126, 1175, 1224, 1275, 1327, 1380, 1434, 1489,
        1513, 1569, 1628, 1686, 1745, 1805, 1867, 1929, 1992, 2021, 2086, 2151,
        2218, 2286, 2355, 2425, 2496, 2528, 2600, 2673, 2749, 2824, 2900, 2977,
        3056, 3135, 3171, 3252, 3334, 3416, 3500, 3585, 3671, 3758, 3798, 3886
    };
    private static final short[][] DATA_WORDS = {
        {
            21, 31, 42, 46, 57, 70, 84, 99, 114, 131, 135, 153,
            171, 189, 209, 229, 251, 273, 297, 321, 345, 354, 381, 407,
            436, 464, 493, 523, 554, 586, 619, 634, 666, 702, 738, 774,
            812, 849, 888, 929, 946, 987, 1028, 1071, 1115, 1160, 1204, 1251,
            1271, 1317, 1368, 1416, 1465, 1517, 1569, 1621, 1674, 1697, 1752, 1807,
            1864, 1920, 1979, 2037, 2096, 2124, 2184, 2245, 2309, 2372, 2436, 2501,
            2568, 2633, 2663, 2732, 2800, 2870, 2940, 3011, 3083, 3156, 3190, 3264
        },
        {
            17, 25, 34, 38, 49, 58, 70, 81, 96, 109, 113, 127,
            143, 157, 175, 191, 209, 227, 247, 267, 287, 296, 317, 339,
            362, 386, 411, 437, 462, 488, 515, 528, 556, 586, 614, 646,
            676, 707, 740, 773, 788, 823, 856, 893, 929, 966, 1004, 1043,
            1059, 1099, 1140, 1180, 1221, 1263, 1307, 1351, 1394, 1415, 1460, 1505,
            1552, 1600, 1649, 1697, 1748, 1770, 1820, 1871, 1925, 1976, 2030, 2083,
            2140, 2195, 2219, 2276, 2334, 2392, 2450, 2509, 2569, 2630, 2658, 2720
        },
        {
            13, 19, 26, 30, 37, 46, 54, 63, 74, 83, 87, 97,
            109, 121, 135, 147, 161, 175, 191, 205, 221, 228, 245, 261,
            280, 298, 317, 337, 358, 376, 397, 408, 428, 452, 474, 498,
            522, 545, 572, 597, 608, 635, 660, 689, 717, 746, 774, 805,
            817, 847, 880, 910, 943, 975, 1009, 1041, 1076, 1091, 1126, 1161,
            1198, 1234, 1271, 1309, 1348, 1366, 1404, 1443, 1485, 1524, 1566, 1607,
            1650, 1693, 1713, 1756, 1800, 1844, 1890, 1935, 1983, 2030, 2050, 2098
        },
        {
            9, 15, 20, 22, 27, 34, 40, 47, 54, 61, 65, 73,
            81, 89, 99, 109, 119, 129, 141, 153, 165, 168, 181, 195,
            208, 220, 235, 251, 264, 280, 295, 302, 318, 334, 352, 368,
            386, 405, 424, 441, 450, 469, 490, 509, 531, 552, 574, 595,
            605, 627, 652, 674, 697, 721, 747, 771, 796, 809, 834, 861,
            892, 914, 941, 969, 998, 1012, 1040, 1069, 1099, 1130, 1160, 1191,
            1222, 1253, 1269, 1300, 1334, 1366, 1400, 1433, 1469, 1504, 1520, 1554
        }
    };

    private final byte[] payloadBytes;
    private final boolean textAvailable;
    private final int version;
    private final int level;
    private final int mask;
    private final int correctedCodewords;
    private final boolean gs1;
    private final EciControl[] eciControls;

    /** Immutable ECI assignment at a byte boundary in the exact payload. */
    public static final class EciControl {
        private final int byteOffset;
        private final int assignment;

        /**
         * Creates an ECI control. The enclosing details validate its offset against the payload.
         * @param byteOffset offset from the start of the exact payload, 0 through 7827
         * @param assignment assignment number, 0 through 999999
         * @throws IllegalArgumentException if either value is outside its range
         */
        public EciControl(final int byteOffset, final int assignment) {
            if (byteOffset < 0 || byteOffset > MAX_PAYLOAD || assignment < 0 || assignment > 999999)
                throw invalid();
            this.byteOffset = byteOffset;
            this.assignment = assignment;
        }

        /**
         * Returns the offset in exact payload bytes. The end of the payload is a legal offset.
         * @return the zero-based byte offset
         */
        public int getByteOffset() { return byteOffset; }

        /**
         * Returns the encoded assignment, including assignments without a supported text codec.
         * @return the ECI assignment number
         */
        public int getAssignment() { return assignment; }
    }

    private HanXinDetails(final byte[] payloadBytes, final boolean textAvailable, final int version,
            final int level, final int mask, final int correctedCodewords, final boolean gs1,
            final EciControl[] eciControls) {
        final int available = 24 * DATA_WORDS[level - 1][version - 1] - 10 * payloadBytes.length;
        int controlBits = 0;
        int previous = 0;
        for (final EciControl control : eciControls) {
            if (control == null || control.byteOffset < previous || control.byteOffset > payloadBytes.length)
                throw invalid();
            previous = control.byteOffset;
            // BWIPP 3f2f6f3, src/hanxin.ps.src addeci: shortest 8/16/24-bit assignment
            // follows the four-bit ECI indicator.
            controlBits += control.assignment < 128 ? 12 : control.assignment < 16384 ? 20 : 28;
        }
        if (3 * controlBits > available) throw invalid();
        this.payloadBytes = payloadBytes;
        this.textAvailable = textAvailable;
        this.version = version;
        this.level = level;
        this.mask = mask;
        this.correctedCodewords = correctedCodewords;
        this.gs1 = gs1;
        this.eciControls = eciControls;
    }

    private static void validateShape(final byte[] payload, final int version, final int level,
            final int mask, final int corrections, final boolean gs1, final int count) {
        if (payload.length > MAX_PAYLOAD || version < 1 || version > TOTAL_WORDS.length
                || level < 1 || level > DATA_WORDS.length || mask < 0 || mask > 3
                || count > MAX_ECI || gs1 && count != 0) throw invalid();
        final int words = DATA_WORDS[level - 1][version - 1];
        // Profile bounds: Numeric emits at most three bytes per ten bits, ECI consumes at least 12.
        if (corrections < 0 || corrections > TOTAL_WORDS[version - 1] - words
                || 10 * payload.length + 36 * count > 24 * words) throw invalid();
    }

    private static IllegalArgumentException invalid() {
        return new IllegalArgumentException("invalid Han Xin evidence");
    }

    /** {@inheritDoc} */
    @Override public byte[] getPayloadBytes() { return payloadBytes.clone(); }

    /** {@inheritDoc} */
    @Override public boolean isTextAvailable() { return textAvailable; }

    /**
     * Returns the physical version.
     * @return the version, 1 through 84
     */
    public int getVersion() { return version; }

    /**
     * Returns the error correction level.
     * @return the level, 1 through 4
     */
    public int getLevel() { return level; }

    /**
     * Returns the data mask.
     * @return the mask, 0 through 3
     */
    public int getMask() { return mask; }

    /**
     * Returns the number of changed payload-block symbols, excluding structural corrections.
     * @return the nonnegative corrected codeword count
     */
    public int getCorrectedCodewords() { return correctedCodewords; }

    /**
     * Reports whether the recognized message used GS1 framing.
     * @return whether the message used GS1 framing
     */
    public boolean isGs1() { return gs1; }

    /**
     * Returns a defensive copy of the ECI controls in encoded order. Repeated and trailing offsets
     * are preserved. GS1 messages have no ECI controls.
     * @return a copy of the ordered controls
     */
    public EciControl[] getEciControls() { return eciControls.clone(); }

    /**
     * Creates a reusable builder with exact bytes and physical evidence. Defaults are available
     * text, no corrections, no GS1 framing and no ECI controls. Each build snapshots caller arrays
     * and validates the applicable version and level limits.
     * @param payloadBytes nonnull exact payload, possibly empty
     * @param version physical version, 1 through 84
     * @param level error correction level, 1 through 4
     * @param mask data mask, 0 through 3
     * @return a new reusable builder
     */
    public static Builder builder(final byte[] payloadBytes, final int version, final int level,
            final int mask) {
        return new Builder(payloadBytes, version, level, mask);
    }

    /** Mutable construction state for independent validated {@link HanXinDetails} values. */
    public static final class Builder {
        private final byte[] payloadBytes;
        private final int version;
        private final int level;
        private final int mask;
        private boolean textAvailable = true;
        private int correctedCodewords;
        private boolean gs1;
        private EciControl[] eciControls = new EciControl[0];

        private Builder(final byte[] payloadBytes, final int version, final int level, final int mask) {
            this.payloadBytes = payloadBytes;
            this.version = version;
            this.level = level;
            this.mask = mask;
        }

        static HanXinDetails fromNative(final byte[] payload, final int[] wire) {
            if (wire.length < HEADER || (wire.length - HEADER) % 2 != 0
                    || (wire[0] & ~1) != 0 || (wire[5] & ~1) != 0) throw invalid();
            final int count = (wire.length - HEADER) / 2;
            validateShape(payload, wire[1], wire[2], wire[3], wire[4], wire[5] != 0, count);
            final EciControl[] controls = new EciControl[count];
            for (int i = 0; i < count; i++) {
                final int index = HEADER + 2 * i;
                controls[i] = new EciControl(wire[index], wire[index + 1]);
            }
            return new HanXinDetails(payload, wire[0] != 0, wire[1], wire[2], wire[3], wire[4],
                    wire[5] != 0, controls);
        }

        /**
         * Sets whether strict Unicode text is available independently of the exact bytes.
         * @param value whether text is available
         * @return this builder
         */
        public Builder textAvailable(final boolean value) { textAvailable = value; return this; }

        /**
         * Sets the number of changed payload-block codewords, excluding structural corrections.
         * @param value count, bounded by the version and correction level
         * @return this builder
         */
        public Builder correctedCodewords(final int value) { correctedCodewords = value; return this; }

        /**
         * Sets whether the symbol used GS1 framing. GS1 evidence cannot have ECI controls.
         * @param value whether GS1 framing was present
         * @return this builder
         */
        public Builder gs1(final boolean value) { gs1 = value; return this; }

        /**
         * Sets controls in encoded order, with nondecreasing offsets within the payload.
         * @param value nonnull control array, snapshotted on build
         * @return this builder
         */
        public Builder eciControls(final EciControl[] value) { eciControls = value; return this; }

        /**
         * Builds a validated snapshot independent of the builder and its input arrays.
         * @return the immutable evidence
         * @throws NullPointerException if a required array is null
         * @throws IllegalArgumentException if the physical evidence or a control is invalid
         */
        public HanXinDetails build() {
            Objects.requireNonNull(payloadBytes);
            Objects.requireNonNull(eciControls);
            validateShape(payloadBytes, version, level, mask, correctedCodewords, gs1, eciControls.length);
            return new HanXinDetails(payloadBytes.clone(), textAvailable, version, level, mask,
                    correctedCodewords, gs1, eciControls.clone());
        }
    }
}
