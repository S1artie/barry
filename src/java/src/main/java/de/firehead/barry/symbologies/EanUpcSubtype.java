// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.symbologies;

/** Canonical physical subtype of an {@link Symbology#EAN_UPC} symbol. */
public enum EanUpcSubtype {
    /** EAN-13, with a thirteen-digit primary. */
    EAN_13(1),
    /** EAN-8, with an eight-digit primary. */
    EAN_8(2),
    /** UPC-A, with a twelve-digit primary. */
    UPC_A(3),
    /** UPC-E, with an eight-digit compressed primary. */
    UPC_E(4);

    private final int id;

    EanUpcSubtype(final int id) { this.id = id; }

    /**
     * Returns the stable native subtype identifier.
     * @return native subtype ID, 1..4
     */
    public int getId() { return id; }
}
