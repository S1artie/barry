// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.output;

import de.firehead.barry.symbologies.ItfSubtype;

/** Physical subtype and scanline evidence of an ITF-family barcode. */
public final class ItfDetails implements BarcodeDetails {
    private final ItfSubtype subtype;
    private final int votes;
    private final int scanlines;

    /**
     * Creates ITF evidence; {@link Barcode} checks the subtype against the exact digit text.
     * @param subtype nonnull physical subtype
     * @param votes agreeing scanlines, at least two and no greater than scanlines
     * @param scanlines tested scanlines, no greater than 21
     * @throws IllegalArgumentException if the subtype or scanline counts are invalid
     */
    private ItfDetails(final ItfSubtype subtype, final int votes, final int scanlines) {
        if (subtype == null || votes < 2 || votes > scanlines || scanlines > 21)
            throw new IllegalArgumentException("invalid barcode evidence");
        this.subtype = subtype;
        this.votes = votes;
        this.scanlines = scanlines;
    }

    private static ItfDetails fromNative(final int subtypeId, final int votes, final int scanlines) {
        final ItfSubtype subtype;
        switch (subtypeId) {
            case 1: subtype = ItfSubtype.STANDARD; break;
            case 2: subtype = ItfSubtype.IATA_2_OF_5; break;
            case 3: subtype = ItfSubtype.ITF_14; break;
            default: throw new IllegalArgumentException("invalid barcode evidence");
        }
        return new ItfDetails(subtype, votes, scanlines);
    }

    /**
     * Returns the validated physical subtype.
     * @return the subtype of the symbol
     */
    public ItfSubtype getSubtype() { return subtype; }

    /**
     * Returns the agreeing scanline count.
     * @return the agreeing scanline count, 2..scanlines
     */
    public int getVotes() { return votes; }

    /**
     * Returns the tested scanline count.
     * @return the tested scanline count, votes..21
     */
    public int getScanlines() { return scanlines; }

    /** {@inheritDoc} */
    @Override
    public boolean isTextAvailable() { return true; }

    /**
     * Creates a builder seeded with the observed evidence.
     * @param subtype observed physical subtype
     * @param votes physical agreeing scanline count
     * @param scanlines tested physical scanline count
     * @return a new builder
     */
    public static Builder builder(final ItfSubtype subtype, final int votes, final int scanlines) {
        return new Builder(subtype, votes, scanlines);
    }

    /** Mutable, call-confined construction state. */
    public static final class Builder {
        private ItfSubtype subtype;
        private int votes;
        private int scanlines;

        private Builder(final ItfSubtype subtype, final int votes, final int scanlines) {
            this.subtype = subtype;
            this.votes = votes;
            this.scanlines = scanlines;
        }

        static ItfDetails fromNative(final int subtypeId, final int votes, final int scanlines) {
            return ItfDetails.fromNative(subtypeId, votes, scanlines);
        }

        /**
         * Sets the observed physical subtype.
         * @param subtype observed physical subtype
         * @return this builder
         */
        public Builder subtype(final ItfSubtype subtype) {
            this.subtype = subtype;
            return this;
        }

        /**
         * Sets the physical agreeing scanline count.
         * @param votes physical agreeing scanline count
         * @return this builder
         */
        public Builder votes(final int votes) {
            this.votes = votes;
            return this;
        }

        /**
         * Sets the tested physical scanline count.
         * @param scanlines tested physical scanline count
         * @return this builder
         */
        public Builder scanlines(final int scanlines) {
            this.scanlines = scanlines;
            return this;
        }

        /**
         * Validates and constructs an immutable snapshot.
         * @return an independent value
         * @throws IllegalArgumentException if the supplied evidence is invalid
         */
        public ItfDetails build() { return new ItfDetails(subtype, votes, scanlines); }
    }
}
