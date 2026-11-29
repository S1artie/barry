// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.symbologies;

/**
 * Selectable physical encoding of a {@link Symbology#GS1_DATABAR} symbol. The observed layout in
 * {@link de.firehead.barry.output.DataBarDetails} may be ambiguous between two encodings.
 */
public enum DataBarSubtype {
    /** Omnidirectional GTIN-14; a single row can be indistinguishable from Truncated. */
    OMNIDIRECTIONAL(1),
    /** Truncated GTIN-14; a single row can be indistinguishable from Omnidirectional. */
    TRUNCATED(2),
    /** Two-row Stacked GTIN-14. */
    STACKED(3),
    /** Two-row Stacked Omnidirectional GTIN-14. */
    STACKED_OMNIDIRECTIONAL(4),
    /** Limited GTIN-14. */
    LIMITED(5),
    /** Single-row Expanded. */
    EXPANDED(6),
    /** Multirow Expanded Stacked. */
    EXPANDED_STACKED(7);

    private final int id;

    DataBarSubtype(final int id) { this.id = id; }

    /**
     * Returns the stable native subtype identifier, independent of family ID.
     * @return native subtype ID, 1..7
     */
    public int getId() { return id; }
}
