// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.symbologies;

/** Canonical physical subtype of a {@link Symbology#ITF} symbol. */
public enum ItfSubtype {
    /** Interleaved 2 of 5 without a canonical GTIN-14 payload. */
    STANDARD(1),
    /** IATA 2 of 5, a discrete encoding with narrow spaces. */
    IATA_2_OF_5(2),
    /** Interleaved 2 of 5 carrying a fourteen-digit payload with a valid GTIN check digit. */
    ITF_14(3);

    private final int id;

    ItfSubtype(final int id) { this.id = id; }

    /**
     * Returns the stable native subtype identifier, independent of family ID.
     * @return native subtype ID, 1..3
     */
    public int getId() { return id; }
}
