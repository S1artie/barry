// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.symbologies;

/** Selectable physical encoding of a {@link Symbology#PDF417} symbol. */
public enum Pdf417Subtype {
    /** Standard PDF417, including both Full and Compact variants. */
    STANDARD(1),
    /** MicroPDF417, using its own row-address patterns and layouts. */
    MICROPDF417(2);

    private final int id;

    Pdf417Subtype(final int id) { this.id = id; }

    /**
     * Returns the stable native subtype identifier, independent of family ID.
     * @return native subtype ID, 1..2
     */
    public int getId() { return id; }
}
