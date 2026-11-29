// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.input.symbologies;

import de.firehead.barry.symbologies.Symbology;

/** Immutable Han Xin family options. */
public final class HanXinOptions implements SymbologyOptions {
    private HanXinOptions() { }

    /** {@inheritDoc} */
    @Override public Symbology getSymbology() { return Symbology.HAN_XIN; }

    /**
     * Creates default Han Xin settings.
     * @return a new immutable value
     */
    public static HanXinOptions defaults() { return builder().build(); }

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
        public HanXinOptions build() { return new HanXinOptions(); }
    }
}
