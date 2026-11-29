// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.input.symbologies;

import de.firehead.barry.symbologies.Symbology;

/** Immutable Aztec family options. */
public final class AztecOptions implements SymbologyOptions {
    private AztecOptions() { }

    /** {@inheritDoc} */
    @Override public Symbology getSymbology() { return Symbology.AZTEC; }

    /**
     * Creates default Aztec settings.
     * @return a new immutable value
     */
    public static AztecOptions defaults() { return builder().build(); }

    /**
     * Creates a reusable builder.
     * @return a new builder
     */
    public static Builder builder() { return new Builder(); }

    /** Mutable, call-confined construction state. */
    public static final class Builder {
        private Builder() { }

        /**
         * Builds an independent immutable option.
         * @return a new option
         */
        public AztecOptions build() { return new AztecOptions(); }
    }
}
