// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.input.symbologies;

import de.firehead.barry.symbologies.DataBarSubtype;
import de.firehead.barry.symbologies.Symbology;
import java.util.Arrays;
import java.util.LinkedHashSet;
import java.util.Optional;

/** Immutable GS1 DataBar family options. */
public final class DataBarOptions implements SymbologyOptions {
    private final Optional<SubtypeSelection<DataBarSubtype>> subtypes;
    private final boolean readLinkedComponent;

    private DataBarOptions(final Builder builder) {
        subtypes = SubtypeSelection.checked(DataBarSubtype.class, builder.subtypes);
        readLinkedComponent = builder.readLinkedComponent;
    }

    /** {@inheritDoc} */
    @Override public Symbology getSymbology() { return Symbology.GS1_DATABAR; }

    /**
     * Returns the immutable physical subtype selection.
     * @return absent for all subtypes, or present with exactly the requested subtypes
     */
    public Optional<SubtypeSelection<DataBarSubtype>> getSubtypes() { return subtypes; }

    /**
     * Returns whether decoding attempts to read a linked component after the primary.
     * @return true to attempt linked-component decoding (the default), false for primary only
     */
    public boolean isReadLinkedComponent() { return readLinkedComponent; }

    /**
     * Creates settings with all physical subtypes and default policies.
     * @return a new immutable value
     */
    public static DataBarOptions defaults() { return builder().build(); }

    /**
     * Creates a reusable builder that reads linked components by default.
     * @return a new builder
     */
    public static Builder builder() { return new Builder(); }

    /** Mutable, call-confined construction state. */
    public static final class Builder {
        private Optional<SubtypeSelection<DataBarSubtype>> subtypes = Optional.empty();
        private boolean readLinkedComponent = true;

        private Builder() { }

        /**
         * Sets the physical subtype selection; the family remains enabled even if it is empty.
         * @param subtypes explicit selection, or empty for all subtypes
         * @return this builder
         */
        public Builder subtypes(final Optional<SubtypeSelection<DataBarSubtype>> subtypes) {
            this.subtypes = subtypes;
            return this;
        }

        /**
         * Sets an explicit physical subtype selection.
         * @param subtypes nonnull present value
         * @return this builder
         * @throws NullPointerException if the value is null
         */
        public Builder subtypes(final SubtypeSelection<DataBarSubtype> subtypes) {
            return subtypes(Optional.of(subtypes));
        }

        /**
         * Immediately snapshots the exact requested physical subtypes.
         * @param values requested subtypes; no entries means no subtype work
         * @return this builder
         * @throws NullPointerException if the array is null
         * @throws IllegalArgumentException if an entry is null
         */
        public Builder subtypes(final DataBarSubtype... values) {
            return subtypes(SubtypeSelection.<DataBarSubtype>builder()
                    .subtypes(new LinkedHashSet<>(Arrays.asList(values))).build());
        }

        /**
         * Controls linked-component payload decoding without changing subtype admission
         * or localization. When disabled, a valid linked primary is returned as linked unread.
         * @param readLinkedComponent whether to attempt linked-component decoding
         * @return this builder
         */
        public Builder readLinkedComponent(final boolean readLinkedComponent) {
            this.readLinkedComponent = readLinkedComponent;
            return this;
        }

        /**
         * Builds an independent immutable option.
         * @return a new option
         * @throws NullPointerException if a required property or wrapper is null
         * @throws IllegalArgumentException if a subtype or bound is invalid
         */
        public DataBarOptions build() { return new DataBarOptions(this); }
    }
}
