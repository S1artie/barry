// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.input.symbologies;

import de.firehead.barry.symbologies.EanUpcSubtype;
import de.firehead.barry.symbologies.Symbology;
import java.util.Arrays;
import java.util.LinkedHashSet;
import java.util.Objects;
import java.util.Optional;

/** Immutable EAN/UPC family options. */
public final class EanUpcOptions implements SymbologyOptions {
    private final Optional<SubtypeSelection<EanUpcSubtype>> subtypes;
    private final SupplementPolicy supplement;

    private EanUpcOptions(final Builder builder) {
        subtypes = SubtypeSelection.checked(EanUpcSubtype.class, builder.subtypes);
        supplement = Objects.requireNonNull(builder.supplement, "supplement");
    }

    /** {@inheritDoc} */
    @Override public Symbology getSymbology() { return Symbology.EAN_UPC; }

    /**
     * Returns the immutable physical subtype selection.
     * @return absent for all subtypes, or present with exactly the requested subtypes
     */
    public Optional<SubtypeSelection<EanUpcSubtype>> getSubtypes() { return subtypes; }

    /** EAN/UPC attachment behavior for decoding; localization does not require a supplement. */
    public enum SupplementPolicy {
        /** Do not search for a supplement. */
        IGNORE(0),
        /** Attach a validated two- or five-digit supplement when present. */
        READ_IF_FOUND(1),
        /** Return the retail barcode only with a validated two-digit supplement. */
        REQUIRE_2(2),
        /** Return the retail barcode only with a validated five-digit supplement. */
        REQUIRE_5(3),
        /** Return the retail barcode only with a validated supplement of either supported length. */
        REQUIRE_2_OR_5(4);

        private final int id;

        SupplementPolicy(final int id) { this.id = id; }

        /**
         * Returns the stable native policy identifier.
         * @return native policy ID, 0..4
         */
        public int getId() { return id; }
    }

    /**
     * Returns the supplement policy for decoding.
     * @return nonnull supplement policy
     */
    public SupplementPolicy getSupplement() { return supplement; }

    /**
     * Creates settings with all physical subtypes and default policies.
     * @return a new immutable value
     */
    public static EanUpcOptions defaults() { return builder().build(); }

    /**
     * Creates a reusable builder.
     * @return a new builder
     */
    public static Builder builder() { return new Builder(); }

    /** Mutable, call-confined construction state. */
    public static final class Builder {
        private Optional<SubtypeSelection<EanUpcSubtype>> subtypes = Optional.empty();
        private SupplementPolicy supplement = SupplementPolicy.IGNORE;

        private Builder() { }

        /**
         * Sets the physical subtype selection; the family remains enabled even if it is empty.
         * @param subtypes explicit selection, or empty for all subtypes
         * @return this builder
         */
        public Builder subtypes(final Optional<SubtypeSelection<EanUpcSubtype>> subtypes) {
            this.subtypes = subtypes;
            return this;
        }

        /**
         * Sets an explicit physical subtype selection.
         * @param subtypes nonnull present value
         * @return this builder
         * @throws NullPointerException if the value is null
         */
        public Builder subtypes(final SubtypeSelection<EanUpcSubtype> subtypes) {
            return subtypes(Optional.of(subtypes));
        }

        /**
         * Immediately snapshots the exact requested physical subtypes.
         * @param values requested subtypes; no entries means no subtype work
         * @return this builder
         * @throws NullPointerException if the array is null
         * @throws IllegalArgumentException if an entry is null
         */
        public Builder subtypes(final EanUpcSubtype... values) {
            return subtypes(SubtypeSelection.<EanUpcSubtype>builder()
                    .subtypes(new LinkedHashSet<>(Arrays.asList(values))).build());
        }

        /**
         * Sets the supplement policy; the default is to ignore supplements.
         * @param supplement nonnull supplement policy
         * @return this builder
         */
        public Builder supplement(final SupplementPolicy supplement) {
            this.supplement = supplement;
            return this;
        }

        /**
         * Builds an independent immutable option.
         * @return a new option
         * @throws NullPointerException if a required property or wrapper is null
         * @throws IllegalArgumentException if a subtype or bound is invalid
         */
        public EanUpcOptions build() { return new EanUpcOptions(this); }
    }
}
