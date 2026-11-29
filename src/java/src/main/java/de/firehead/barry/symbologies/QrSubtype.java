// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.symbologies;

/** Physical encoding of a {@link Symbology#QR_CODE} symbol. */
public enum QrSubtype {
    /** Original QR Code Model 1. */
    MODEL_1(1),
    /** QR Code Model 2. */
    MODEL_2(2),
    /** Micro QR Code, versions M1 through M4. */
    MICRO_QR(3);

    private final int id;

    QrSubtype(final int id) { this.id = id; }

    /**
     * Returns the stable native subtype identifier, independent of family ID.
     * @return native subtype ID, 1..3
     */
    public int getId() { return id; }
}
