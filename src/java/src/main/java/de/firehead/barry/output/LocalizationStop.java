// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.output;

/** Why localization or decoding stopped; complete means the configured passes finished. */
public enum LocalizationStop {
    /** Configured passes finished; not an exhaustive-recall guarantee. */
    COMPLETE(0),
    /** Public-call budget elapsed; results may be partial. */
    DEADLINE(1),
    /** Configured region capacity stopped further search. */
    REGION_LIMIT(2),
    /** Internal bounded-work allowance stopped further search. */
    WORK_LIMIT(3);

    /** Stable native transport stop code; not an enum ordinal contract. */
    private final int id;

    /**
     * Returns the stable native stop code, 0..3; not an enum ordinal contract.
     * @return the stable native stop code, 0..3; not an enum ordinal contract
     */
    public int getId() { return id; }

    LocalizationStop(final int id) {
        this.id = id;
    }

    /**
     * Maps a validated native transport code.
     * @param id stable native stop code, 0..3
     * @return matching stop reason
     * @throws IllegalStateException if the code is unknown
     */
    static LocalizationStop fromId(final int id) {
        switch (id) {
            case 0: return COMPLETE;
            case 1: return DEADLINE;
            case 2: return REGION_LIMIT;
            case 3: return WORK_LIMIT;
            default: throw new IllegalStateException("invalid localization stop reason");
        }
    }
}
