// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.internal;

import de.firehead.barry.input.SymbologySelection;
import java.util.Objects;

/** Unsupported Java transport for the ten validated JNI12 selection words. */
public final class SelectionWords {
    /** All maintained family bits. */
    public static final int ALL_FAMILIES = 0xfee70;
    /** All EAN/UPC subtype bits. */
    public static final int ALL_EAN_UPC = 15;
    /** All ITF subtype bits. */
    public static final int ALL_ITF = 7;
    /** All QR subtype bits. */
    public static final int ALL_QR = 7;
    /** All PDF417 subtype bits. */
    public static final int ALL_PDF417 = 3;
    /** All GS1 DataBar subtype bits. */
    public static final int ALL_DATA_BAR = 127;

    /** Enabled family bits. */
    public final int enabledMask;
    /** Enabled EAN/UPC subtype bits. */
    public final int eanUpcSubtypes;
    /** Stable EAN/UPC supplement policy ID. */
    public final int supplementPolicy;
    /** Enabled ITF subtype bits. */
    public final int itfSubtypes;
    /** Inclusive ITF minimum digit count. */
    public final int itfMinLength;
    /** Inclusive ITF maximum digit count, or -1 for unbounded. */
    public final int itfMaxLength;
    /** Enabled QR subtype bits. */
    public final int qrSubtypes;
    /** Enabled PDF417 subtype bits. */
    public final int pdf417Subtypes;
    /** Enabled GS1 DataBar subtype bits. */
    public final int dataBarSubtypes;
    /** GS1 DataBar linked-component read flag (0 or 1). */
    public final int dataBarReadLinkedComponent;

    private static volatile Access access;

    /**
     * Validates every word, including child settings whose parent is disabled.
     * @param enabledMask family bits
     * @param eanUpcSubtypes EAN/UPC subtype bits
     * @param supplementPolicy stable supplement policy ID
     * @param itfSubtypes ITF subtype bits
     * @param itfMinLength inclusive nonnegative minimum
     * @param itfMaxLength inclusive maximum, or -1 for unbounded
     * @param qrSubtypes QR subtype bits
     * @param pdf417Subtypes PDF417 subtype bits
     * @param dataBarSubtypes GS1 DataBar subtype bits
     * @param dataBarReadLinkedComponent 1 to read linked components or 0 for primary only
     * @throws IllegalArgumentException if any word is invalid
     */
    public SelectionWords(final int enabledMask, final int eanUpcSubtypes,
            final int supplementPolicy, final int itfSubtypes, final int itfMinLength,
            final int itfMaxLength, final int qrSubtypes, final int pdf417Subtypes,
            final int dataBarSubtypes, final int dataBarReadLinkedComponent) {
        if ((enabledMask & ~ALL_FAMILIES) != 0)
            throw new IllegalArgumentException("unsupported symbology mask: " + enabledMask);
        validateSubtypes(eanUpcSubtypes, ALL_EAN_UPC, "EAN/UPC");
        if (supplementPolicy < 0 || supplementPolicy > 4)
            throw new IllegalArgumentException("unknown EAN/UPC supplement policy");
        validateSubtypes(itfSubtypes, ALL_ITF, "ITF");
        if (itfMinLength < 0 || (itfMaxLength != -1 && itfMaxLength < itfMinLength))
            throw new IllegalArgumentException(
                    "ITF bounds must be nonnegative and maximum must not be less than minimum");
        validateSubtypes(qrSubtypes, ALL_QR, "QR");
        validateSubtypes(pdf417Subtypes, ALL_PDF417, "PDF417");
        validateSubtypes(dataBarSubtypes, ALL_DATA_BAR, "DataBar");
        if (dataBarReadLinkedComponent != 0 && dataBarReadLinkedComponent != 1)
            throw new IllegalArgumentException("DataBar linked-component read flag must be 0 or 1");
        this.enabledMask = enabledMask;
        this.eanUpcSubtypes = eanUpcSubtypes;
        this.supplementPolicy = supplementPolicy;
        this.itfSubtypes = itfSubtypes;
        this.itfMinLength = itfMinLength;
        this.itfMaxLength = itfMaxLength;
        this.qrSubtypes = qrSubtypes;
        this.pdf417Subtypes = pdf417Subtypes;
        this.dataBarSubtypes = dataBarSubtypes;
        this.dataBarReadLinkedComponent = dataBarReadLinkedComponent;
    }

    private static void validateSubtypes(final int mask, final int allowed, final String family) {
        if ((mask & ~allowed) != 0)
            throw new IllegalArgumentException("unknown " + family + " subtype bits");
    }

    /**
     * Converts a stable one-based native ID to its mask bit.
     * @param id stable native ID
     * @return the corresponding bit
     */
    public static int bit(final int id) { return 1 << (id - 1); }

    /**
     * Tests membership by stable native ID.
     * @param mask enabled bits
     * @param id stable native ID
     * @return whether the corresponding bit is enabled
     */
    public static boolean has(final int mask, final int id) { return (mask & bit(id)) != 0; }

    /** Classloader-local access to the public selection's private projection and raw ingress. */
    public interface Access {
        /**
         * Returns cached dispatch words.
         * @param selection nonnull immutable selection
         * @return cached words
         */
        SelectionWords wordsOf(SymbologySelection selection);
        /**
         * Builds a sparse public selection from validated raw words.
         * @param words exact validated record
         * @return the sparse selection retaining that record
         */
        SymbologySelection fromRaw(SelectionWords words);
    }

    /** Initializes the access bridge without creating an owner or loading native code. */
    public static void initialize() {
        if (access == null) {
            try {
                Class.forName(SymbologySelection.class.getName(), true,
                        SymbologySelection.class.getClassLoader());
            } catch (final ClassNotFoundException | LinkageError | SecurityException failure) {
                throw new IllegalStateException("native selection assembly unavailable", failure);
            }
            if (access == null) throw new IllegalStateException("native selection assembly unavailable");
        }
    }

    /**
     * Registers the access bridge once from the selection class initializer.
     * @param implementation the defining classloader's accessor
     * @throws IllegalStateException if already registered
     */
    public static void register(final Access implementation) {
        Objects.requireNonNull(implementation, "selection access");
        synchronized (SelectionWords.class) {
            if (access != null) throw new IllegalStateException("native selection already registered");
            access = implementation;
        }
    }

    /**
     * Returns the exact cached projection of a previously built selection.
     * @param selection nonnull immutable selection
     * @return the cached selection words
     */
    public static SelectionWords wordsOf(final SymbologySelection selection) {
        return access.wordsOf(Objects.requireNonNull(selection, "selection"));
    }

    /**
     * Validates raw11 words and retains their exact record as the compiled projection.
     * @param enabledMask family bits
     * @param eanUpcSubtypes EAN/UPC subtype bits
     * @param supplementPolicy stable supplement policy ID
     * @param itfSubtypes ITF subtype bits
     * @param itfMinLength inclusive nonnegative minimum
     * @param itfMaxLength inclusive maximum, or -1 for unbounded
     * @param qrSubtypes QR subtype bits
     * @param pdf417Subtypes PDF417 subtype bits
     * @param dataBarSubtypes GS1 DataBar subtype bits
     * @param dataBarReadLinkedComponent 1 to read linked components or 0 for primary only
     * @return the sparse selection retaining the validated raw words
     * @throws IllegalArgumentException if any word is invalid
     */
    public static SymbologySelection fromRaw(final int enabledMask, final int eanUpcSubtypes,
            final int supplementPolicy, final int itfSubtypes, final int itfMinLength,
            final int itfMaxLength, final int qrSubtypes, final int pdf417Subtypes,
            final int dataBarSubtypes, final int dataBarReadLinkedComponent) {
        initialize();
        return access.fromRaw(new SelectionWords(enabledMask, eanUpcSubtypes, supplementPolicy,
                itfSubtypes, itfMinLength, itfMaxLength, qrSubtypes, pdf417Subtypes,
                dataBarSubtypes, dataBarReadLinkedComponent));
    }
}
