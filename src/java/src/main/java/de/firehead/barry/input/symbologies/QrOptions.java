// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.input.symbologies;

import de.firehead.barry.symbologies.QrSubtype;
import de.firehead.barry.symbologies.Symbology;
import java.util.Arrays;
import java.util.LinkedHashSet;
import java.util.Optional;

/** Immutable QR family options. */
public final class QrOptions implements SymbologyOptions {
    private final Optional<SubtypeSelection<QrSubtype>> subtypes;

    private QrOptions(final Builder builder) {
        subtypes = SubtypeSelection.checked(QrSubtype.class, builder.subtypes);
    }

    /** {@inheritDoc} */
    @Override public Symbology getSymbology() { return Symbology.QR_CODE; }

    /**
     * Returns the immutable physical subtype selection.
     * @return absent for all subtypes, or present with exactly the requested subtypes
     */
    public Optional<SubtypeSelection<QrSubtype>> getSubtypes() { return subtypes; }

    /**
     * Creates settings with all physical subtypes and default policies.
     * @return a new immutable value
     */
    public static QrOptions defaults() { return builder().build(); }

    /**
     * Creates a reusable builder.
     * @return a new builder
     */
    public static Builder builder() { return new Builder(); }

    /** Mutable, call-confined construction state. */
    public static final class Builder {
        private Optional<SubtypeSelection<QrSubtype>> subtypes = Optional.empty();

        private Builder() { }

        /**
         * Sets the physical subtype selection; the family remains enabled even if it is empty.
         * @param subtypes explicit selection, or empty for all subtypes
         * @return this builder
         */
        public Builder subtypes(final Optional<SubtypeSelection<QrSubtype>> subtypes) {
            this.subtypes = subtypes;
            return this;
        }

        /**
         * Sets an explicit physical subtype selection.
         * @param subtypes nonnull present value
         * @return this builder
         * @throws NullPointerException if the value is null
         */
        public Builder subtypes(final SubtypeSelection<QrSubtype> subtypes) {
            return subtypes(Optional.of(subtypes));
        }

        /**
         * Immediately snapshots the exact requested physical subtypes.
         * @param values requested subtypes; no entries means no subtype work
         * @return this builder
         * @throws NullPointerException if the array is null
         * @throws IllegalArgumentException if an entry is null
         */
        public Builder subtypes(final QrSubtype... values) {
            return subtypes(SubtypeSelection.<QrSubtype>builder()
                    .subtypes(new LinkedHashSet<>(Arrays.asList(values))).build());
        }

        /**
         * Builds an independent immutable option.
         * @return a new option
         * @throws NullPointerException if a required property or wrapper is null
         * @throws IllegalArgumentException if a subtype or bound is invalid
         */
        public QrOptions build() { return new QrOptions(this); }
    }
}
