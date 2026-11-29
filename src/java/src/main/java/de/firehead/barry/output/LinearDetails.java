// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.output;

/** Immutable scanline evidence for Code 128, Code 39 and Code 93. */
public final class LinearDetails implements BarcodeDetails {
    private final int votes;
    private final int scanlines;

    /**
     * Creates validated linear evidence, not a calibrated confidence estimate.
     *
     * @param votes agreeing scanlines, at least two and no greater than scanlines
     * @param scanlines tested scanlines, no greater than 21
     * @throws IllegalArgumentException if {@code 2 <= votes <= scanlines <= 21} does not hold
     */
    private LinearDetails(final int votes, final int scanlines) {
        if (votes < 2 || votes > scanlines || scanlines > 21)
            throw new IllegalArgumentException("invalid barcode evidence");
        this.votes = votes;
        this.scanlines = scanlines;
    }

    /**
     * Returns the agreeing scanline count, 2..scanlines.
     * @return the agreeing scanline count, 2..scanlines
     */
    public int getVotes() { return votes; }

    /**
     * Returns the tested scanline count, votes..21.
     * @return the tested scanline count, votes..21
     */
    public int getScanlines() { return scanlines; }

    /** {@inheritDoc} */
    @Override
    public boolean isTextAvailable() { return true; }

    /**
     * Creates a builder seeded with the observed evidence.
     * @param votes physical agreeing scanline count
     * @param scanlines tested physical scanline count
     * @return a new builder
     */
    public static Builder builder(final int votes, final int scanlines) {
        return new Builder(votes, scanlines);
    }

    /** Mutable, call-confined construction state. */
    public static final class Builder {
        private int votes;
        private int scanlines;

        private Builder(final int votes, final int scanlines) {
            this.votes = votes;
            this.scanlines = scanlines;
        }

        static LinearDetails fromNative(final int votes, final int scanlines) {
            return new LinearDetails(votes, scanlines);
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
        public LinearDetails build() { return new LinearDetails(votes, scanlines); }
    }
}
