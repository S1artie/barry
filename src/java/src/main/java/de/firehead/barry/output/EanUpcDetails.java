// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.output;

import de.firehead.barry.symbologies.EanUpcSubtype;
import java.util.Optional;

/** Immutable EAN/UPC subtype, exact optional supplement and primary scanline evidence. */
public final class EanUpcDetails implements BarcodeDetails {
    private final EanUpcSubtype subtype;
    private final Optional<String> supplement;
    private final int votes;
    private final int scanlines;

    /**
     * Creates retail evidence; {@link Barcode} checks it against the combined text.
     * @param subtype nonnull physical subtype
     * @param supplement exact two or five ASCII digits, or empty when absent
     * @param votes agreeing primary scanlines, at least two and no greater than scanlines
     * @param scanlines tested primary scanlines, no greater than 21
     * @throws IllegalArgumentException if the subtype, supplement or scanline counts are invalid
     */
    private EanUpcDetails(final EanUpcSubtype subtype, final Optional<String> supplement,
            final int votes, final int scanlines) {
        if (subtype == null || supplement == null || votes < 2 || votes > scanlines || scanlines > 21)
            throw invalidEvidence();
        if (supplement.isPresent()) {
            final String digits = supplement.get();
            if ((digits.length() != 2 && digits.length() != 5)
                    || !OutputSupport.asciiDigits(digits, digits.length())) throw invalidEvidence();
        }
        this.subtype = subtype;
        this.supplement = supplement;
        this.votes = votes;
        this.scanlines = scanlines;
    }

    private static EanUpcDetails fromNative(final int subtypeId, final int suffixLength, final String text,
            final int votes, final int scanlines) {
        final EanUpcSubtype subtype;
        switch (subtypeId) {
            case 1: subtype = EanUpcSubtype.EAN_13; break;
            case 2: subtype = EanUpcSubtype.EAN_8; break;
            case 3: subtype = EanUpcSubtype.UPC_A; break;
            case 4: subtype = EanUpcSubtype.UPC_E; break;
            default: throw invalidEvidence();
        }
        if (text == null || (suffixLength != 0 && suffixLength != 2 && suffixLength != 5)
                || text.length() != OutputSupport.eanUpcPrimaryLength(subtype) + suffixLength)
            throw invalidEvidence();
        final Optional<String> supplement = suffixLength == 0 ? Optional.empty()
                : Optional.of(text.substring(text.length() - suffixLength));
        return new EanUpcDetails(subtype, supplement, votes, scanlines);
    }

    void validateText(final String text) {
        final int primaryLength = OutputSupport.eanUpcPrimaryLength(subtype);
        final String suffix = supplement.orElse("");
        if (text.length() != primaryLength + suffix.length() || !text.endsWith(suffix)
                || !OutputSupport.asciiDigits(text, primaryLength)) throw invalidEvidence();
    }

    private static IllegalArgumentException invalidEvidence() {
        return new IllegalArgumentException("invalid barcode evidence");
    }

    /**
     * Returns the validated physical subtype.
     * @return the subtype of the primary retail symbol
     */
    public EanUpcSubtype getSubtype() { return subtype; }

    /**
     * Returns the exact supplemental digits at the end of the barcode's text.
     * @return two or five ASCII digits, including leading zeros, or empty when absent
     */
    public Optional<String> getSupplement() { return supplement; }

    /**
     * Returns the agreeing primary scanline count.
     * @return the agreeing scanline count, 2..scanlines
     */
    public int getVotes() { return votes; }

    /**
     * Returns the tested primary scanline count.
     * @return the tested scanline count, votes..21
     */
    public int getScanlines() { return scanlines; }

    /** {@inheritDoc} */
    @Override
    public boolean isTextAvailable() { return true; }

    /**
     * Creates a builder seeded with the observed evidence.
     * @param subtype observed retail subtype
     * @param votes physical agreeing scanline count
     * @param scanlines tested physical scanline count
     * @return a new builder
     */
    public static Builder builder(final EanUpcSubtype subtype, final int votes, final int scanlines) {
        return new Builder(subtype, votes, scanlines);
    }

    /** Mutable, call-confined construction state. */
    public static final class Builder {
        private EanUpcSubtype subtype;
        private int votes;
        private int scanlines;
        private Optional<String> supplement = Optional.empty();

        private Builder(final EanUpcSubtype subtype, final int votes, final int scanlines) {
            this.subtype = subtype;
            this.votes = votes;
            this.scanlines = scanlines;
        }

        static EanUpcDetails fromNative(final int subtypeId, final int suffixLength,
                final String text, final int votes, final int scanlines) {
            return EanUpcDetails.fromNative(subtypeId, suffixLength, text, votes, scanlines);
        }

        /**
         * Sets the observed retail subtype.
         * @param subtype observed retail subtype
         * @return this builder
         */
        public Builder subtype(final EanUpcSubtype subtype) {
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
         * Sets the observed supplement.
         * @param supplement exact two or five digits, or empty for absent
         * @return this builder
         */
        public Builder supplement(final Optional<String> supplement) {
            this.supplement = supplement;
            return this;
        }

        /**
         * Sets a present observed supplement.
         * @param supplement nonnull present value
         * @return this builder
         * @throws NullPointerException if the value is null
         */
        public Builder supplement(final String supplement) {
            return supplement(Optional.of(supplement));
        }

        /**
         * Validates and constructs an immutable snapshot.
         * @return an independent value
         * @throws IllegalArgumentException if the supplied evidence is invalid
         */
        public EanUpcDetails build() { return new EanUpcDetails(subtype, supplement, votes, scanlines); }
    }
}
