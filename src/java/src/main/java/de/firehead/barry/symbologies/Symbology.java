// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.symbologies;

/** Barcode families supported by every maintained deployment. */
public enum Symbology {
    /** Code 128 linear symbol. */
    CODE_128(5),
    /** Code 39 linear symbol, basic uppercase alphabet. */
    CODE_39(6),
    /** Code 93 linear symbol with ASCII interpretation. */
    CODE_93(7),
    /** Model 1, Model 2 or Micro QR with {@link de.firehead.barry.output.QRDetails}. */
    QR_CODE(10),
    /** ECC200 Data Matrix with exact copied bytes and interpretation metadata. */
    DATA_MATRIX(11),
    /** Full, Compact or Micro PDF417 with exact bytes and control metadata. */
    PDF417(12),
    /** Compact or Full-Range Aztec Code with exact copied payload and append metadata. */
    AZTEC(14),
    /** Hexagonal MaxiCode with exact bytes and mode, carrier, ECI and append metadata. */
    MAXICODE(15),
    /** GS1 DataBar with {@link de.firehead.barry.output.DataBarDetails} Composite evidence. */
    GS1_DATABAR(16),
    /** AIM DotCode with {@link de.firehead.barry.output.DotCodeDetails} metadata. */
    DOTCODE(17),
    /** EAN/UPC retail family with {@link de.firehead.barry.output.EanUpcDetails}. */
    EAN_UPC(18),
    /** ITF family with {@link de.firehead.barry.output.ItfDetails} physical subtype evidence. */
    ITF(19),
    /** Han Xin interoperability profile with {@link de.firehead.barry.output.HanXinDetails}. */
    HAN_XIN(20);

    private final int id;

    Symbology(final int id) { this.id = id; }

    /**
     * Returns the stable native identifier, not the declaration ordinal.
     * @return native family ID, 5..20 excluding retired IDs 8, 9 and 13
     */
    public int getId() { return id; }
}
