// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.input.symbologies;

import de.firehead.barry.symbologies.Symbology;

/** Immutable Data Matrix family options. */
public final class DataMatrixOptions implements SymbologyOptions {
    private DataMatrixOptions() { }

    /** {@inheritDoc} */
    @Override public Symbology getSymbology() { return Symbology.DATA_MATRIX; }

    /**
     * Creates default Data Matrix settings.
     * @return a new immutable value
     */
    public static DataMatrixOptions defaults() { return builder().build(); }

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
        public DataMatrixOptions build() { return new DataMatrixOptions(); }
    }
}
