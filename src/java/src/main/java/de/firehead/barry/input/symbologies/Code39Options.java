// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.input.symbologies;

import de.firehead.barry.symbologies.Symbology;

/** Immutable Code 39 family options. */
public final class Code39Options implements SymbologyOptions {
    private Code39Options() { }

    /** {@inheritDoc} */
    @Override public Symbology getSymbology() { return Symbology.CODE_39; }

    /**
     * Creates default Code 39 settings.
     * @return a new immutable value
     */
    public static Code39Options defaults() { return builder().build(); }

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
        public Code39Options build() { return new Code39Options(); }
    }
}
