// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.input.symbologies;

import de.firehead.barry.symbologies.ItfSubtype;
import de.firehead.barry.symbologies.Symbology;
import java.util.Arrays;
import java.util.LinkedHashSet;
import java.util.Objects;
import java.util.Optional;
import java.util.OptionalInt;

/** Immutable ITF family options. */
public final class ItfOptions implements SymbologyOptions {
    private final Optional<SubtypeSelection<ItfSubtype>> subtypes;
    private final OptionalInt minLength;
    private final OptionalInt maxLength;

    private ItfOptions(final Builder builder) {
        subtypes = SubtypeSelection.checked(ItfSubtype.class, builder.subtypes);
        minLength = Objects.requireNonNull(builder.minLength, "minLength");
        maxLength = Objects.requireNonNull(builder.maxLength, "maxLength");
        if (minLength.orElse(0) < 0 || maxLength.orElse(Integer.MAX_VALUE) < minLength.orElse(0))
            throw new IllegalArgumentException(
                    "ITF bounds must be nonnegative and maximum must not be less than minimum");
    }

    /** {@inheritDoc} */
    @Override public Symbology getSymbology() { return Symbology.ITF; }

    /**
     * Returns the immutable physical subtype selection.
     * @return absent for all subtypes, or present with exactly the requested subtypes
     */
    public Optional<SubtypeSelection<ItfSubtype>> getSubtypes() { return subtypes; }

    /**
     * Returns the inclusive minimum for decoding.
     * @return nonnegative digit count, or empty for no lower restriction
     */
    public OptionalInt getMinLength() { return minLength; }

    /**
     * Returns the inclusive maximum for decoding.
     * @return nonnegative digit count, or empty for unbounded; zero excludes all decoded ITF
     */
    public OptionalInt getMaxLength() { return maxLength; }

    /**
     * Creates settings with all physical subtypes and default policies.
     * @return a new immutable value
     */
    public static ItfOptions defaults() { return builder().build(); }

    /**
     * Creates a reusable builder.
     * @return a new builder
     */
    public static Builder builder() { return new Builder(); }

    /** Mutable, call-confined construction state. */
    public static final class Builder {
        private Optional<SubtypeSelection<ItfSubtype>> subtypes = Optional.empty();
        private OptionalInt minLength = OptionalInt.empty();
        private OptionalInt maxLength = OptionalInt.empty();

        private Builder() { }

        /**
         * Sets the physical subtype selection; the family remains enabled even if it is empty.
         * @param subtypes explicit selection, or empty for all subtypes
         * @return this builder
         */
        public Builder subtypes(final Optional<SubtypeSelection<ItfSubtype>> subtypes) {
            this.subtypes = subtypes;
            return this;
        }

        /**
         * Sets an explicit physical subtype selection.
         * @param subtypes nonnull present value
         * @return this builder
         * @throws NullPointerException if the value is null
         */
        public Builder subtypes(final SubtypeSelection<ItfSubtype> subtypes) {
            return subtypes(Optional.of(subtypes));
        }

        /**
         * Immediately snapshots the exact requested physical subtypes.
         * @param values requested subtypes; no entries means no subtype work
         * @return this builder
         * @throws NullPointerException if the array is null
         * @throws IllegalArgumentException if an entry is null
         */
        public Builder subtypes(final ItfSubtype... values) {
            return subtypes(SubtypeSelection.<ItfSubtype>builder()
                    .subtypes(new LinkedHashSet<>(Arrays.asList(values))).build());
        }

        /**
         * Sets the inclusive lower digit bound.
         * @param minLength nonnegative bound (zero is present), or empty for no restriction
         * @return this builder
         */
        public Builder minLength(final OptionalInt minLength) {
            this.minLength = minLength;
            return this;
        }

        /**
         * Sets a present inclusive lower digit bound.
         * @param minLength present value
         * @return this builder
         */
        public Builder minLength(final int minLength) {
            return minLength(OptionalInt.of(minLength));
        }

        /**
         * Sets the inclusive upper digit bound.
         * @param maxLength nonnegative bound (zero is present), or empty for no restriction
         * @return this builder
         */
        public Builder maxLength(final OptionalInt maxLength) {
            this.maxLength = maxLength;
            return this;
        }

        /**
         * Sets a present inclusive upper digit bound.
         * @param maxLength present value
         * @return this builder
         */
        public Builder maxLength(final int maxLength) {
            return maxLength(OptionalInt.of(maxLength));
        }

        /**
         * Builds an independent immutable option.
         * @return a new option
         * @throws NullPointerException if a required property or wrapper is null
         * @throws IllegalArgumentException if a subtype or bound is invalid
         */
        public ItfOptions build() { return new ItfOptions(this); }
    }
}
