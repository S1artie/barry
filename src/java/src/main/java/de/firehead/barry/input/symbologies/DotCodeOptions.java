// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.input.symbologies;

import de.firehead.barry.symbologies.Symbology;

/** Immutable DotCode family options. */
public final class DotCodeOptions implements SymbologyOptions {
    private DotCodeOptions() { }

    /** {@inheritDoc} */
    @Override public Symbology getSymbology() { return Symbology.DOTCODE; }

    /**
     * Creates default DotCode settings.
     * @return a new immutable value
     */
    public static DotCodeOptions defaults() { return builder().build(); }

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
        public DotCodeOptions build() { return new DotCodeOptions(); }
    }
}
