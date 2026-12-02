// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.output;

import de.firehead.barry.symbologies.EanUpcSubtype;
import de.firehead.barry.symbologies.ItfSubtype;
import de.firehead.barry.symbologies.Symbology;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Objects;
import java.util.OptionalInt;

/** Shared text validation and immutable output snapshots. */
final class OutputSupport {
    private static final int DATA_BAR_MAX_TEXT_BYTES = 512;

    private OutputSupport() { }

    /** Projects only a field's canonical wire absence value; all other values are validated. */
    static OptionalInt optionalInt(final int value, final int absent) {
        return value == absent ? OptionalInt.empty() : OptionalInt.of(value);
    }

    /** Checks that an append index and count are both absent or form an in-range pair. */
    static boolean validAppend(final OptionalInt index, final OptionalInt count,
            final int minCount, final int maxCount) {
        Objects.requireNonNull(index);
        Objects.requireNonNull(count);
        if (index.isPresent() != count.isPresent()) return false;
        if (!count.isPresent()) return true;
        final int parts = count.getAsInt();
        final int part = index.getAsInt();
        return parts >= minCount && parts <= maxCount && part >= 0 && part < parts;
    }

    /**
     * Counts well-formed UTF-16 as bounded UTF-8.
     * @param text nonnull presentation
     * @param limit maximum UTF-8 byte count
     * @throws IllegalStateException for malformed UTF-16 or excessive length
     */
    private static void validateUtf8(final String text, final int limit) {
        int bytes = 0;
        for (int i = 0; i < text.length(); i++) {
            final char value = text.charAt(i);
            if (value < 128) bytes++;
            else if (value < 2048) bytes += 2;
            else if (Character.isHighSurrogate(value)) {
                if (++i >= text.length() || !Character.isLowSurrogate(text.charAt(i))) {
                    throw new IllegalStateException("generated barcode UTF-16 is invalid");
                }
                bytes += 4;
            } else if (Character.isLowSurrogate(value)) {
                throw new IllegalStateException("generated barcode UTF-16 is invalid");
            } else bytes += 3;
            if (bytes > limit) throw new IllegalStateException("generated barcode payload is invalid");
        }
    }

    /**
     * Validates format-specific presentation without decoding pixels.
     * @param text Unicode presentation
     * @param symbology canonical enum identity
     * @throws IllegalStateException if text is null, malformed or outside format limits
     */
    static void validateText(final String text, final Symbology symbology) {
        if (text == null || symbology == null) {
            throw new IllegalStateException("generated barcode payload is invalid");
        }
        switch (symbology) {
            case QR_CODE: case DATA_MATRIX: case PDF417: case AZTEC: case MAXICODE:
                validateUtf8(text, 8192);
                return;
            case DOTCODE:
                validateUtf8(text, 7370);
                return;
            case HAN_XIN:
                validateUtf8(text, 13056);
                return;
            case GS1_DATABAR:
                if (!validDataBarTextLength(text.length()))
                    throw new IllegalStateException("generated barcode payload is invalid");
                return;
            default: break;
        }
        if (text.isEmpty()) throw new IllegalStateException("generated barcode payload is invalid");
        boolean valid;
        switch (symbology) {
            case CODE_128: valid = true; break;
            case CODE_39: valid = text.length() >= 1 && text.length() <= 64; break;
            case CODE_93: valid = text.length() >= 1 && text.length() <= 120; break;
            default: throw new IllegalStateException("generated symbology is invalid");
        }
        final boolean code39 = symbology == Symbology.CODE_39;
        final boolean code93 = symbology == Symbology.CODE_93;
        int bytes = 0;
        for (int i = 0; i < text.length(); i++) {
            final char value = text.charAt(i);
            valid &= value <= 255;
            if (code39) {
                valid &= "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-. $/+%".indexOf(value) >= 0;
            } else if (code93) {
                valid &= value <= 127;
            }
            bytes += value < 128 ? 1 : 2;
        }
        if (!valid || bytes > 256) {
            throw new IllegalStateException("generated barcode payload is invalid");
        }
    }

    static boolean validDataBarTextLength(final int length) {
        return length > 0 && length <= DATA_BAR_MAX_TEXT_BYTES;
    }

    static boolean isAsciiDigit(final int value) { return value >= '0' && value <= '9'; }

    static boolean asciiDigits(final String text, final int length) {
        for (int i = 0; i < length; i++) {
            if (!isAsciiDigit(text.charAt(i))) return false;
        }
        return true;
    }

    static void validateItfText(final String text, final ItfSubtype subtype) {
        final int length = text.length();
        final boolean validLength;
        switch (subtype) {
            case STANDARD: validLength = length >= 2 && length <= 128 && length % 2 == 0; break;
            case IATA_2_OF_5: validLength = length >= 1 && length <= 81; break;
            case ITF_14: validLength = length == 14; break;
            default: throw new AssertionError(subtype);
        }
        if (!validLength || !asciiDigits(text, length))
            throw new IllegalArgumentException("invalid barcode evidence");
        if (subtype == ItfSubtype.IATA_2_OF_5 || length != 14) return;
        int checksum = 0;
        for (int i = 0; i < length; i++)
            checksum += (text.charAt(i) - '0') * (i % 2 == 0 ? 3 : 1);
        if ((checksum % 10 == 0) != (subtype == ItfSubtype.ITF_14))
            throw new IllegalArgumentException("invalid barcode evidence");
    }

    static int eanUpcPrimaryLength(final EanUpcSubtype subtype) {
        switch (subtype) {
            case EAN_13: return 13;
            case EAN_8: case UPC_E: return 8;
            case UPC_A: return 12;
            default: throw new AssertionError(subtype);
        }
    }

    static boolean validDataBarCharacter(final int value, final int previous) {
        return value >= ' ' && value <= '~' || value == 0x1d && previous != 0x1d;
    }

    /** Checks the ASCII/GS grammar within a single counted element-data segment. */
    static boolean validDataBarElement(final String text, final int start, final int end) {
        return start < end && isAsciiDigit(text.charAt(start)) && validDataBarText(text, start, end);
    }

    /** Checks a counted ordinary secondary, which may begin without an AI. */
    static boolean validDataBarText(final String text, final int start, final int end) {
        if (start == end) return false;
        int previous = 0x1d; // A leading GS is not data.
        for (int i = start; i < end; i++) {
            final char value = text.charAt(i);
            if (!validDataBarCharacter(value, previous)) return false;
            previous = value;
        }
        return previous != 0x1d;
    }

    /** Uses only GS1's closed table of predefined-length AI prefixes, not an AI registry. */
    static boolean dataBarJoinNeedsGs(final String text, final int end) {
        for (int start = 0; start < end;) {
            if (end - start < 2 || !isAsciiDigit(text.charAt(start))
                    || !isAsciiDigit(text.charAt(start + 1))) throw invalidDataBar();
            final int ai = (text.charAt(start) - '0') * 10 + text.charAt(start + 1) - '0';
            final int length;
            if (ai == 0) length = 20;
            else if (ai <= 3 || ai == 41) length = 16;
            else if (ai == 4) length = 18;
            else if (ai >= 11 && ai <= 19) length = 8;
            else if (ai == 20) length = 4;
            else if (ai >= 31 && ai <= 36) length = 10;
            else {
                int separator = start + 2;
                while (separator < end && text.charAt(separator) != 0x1d) separator++;
                if (separator - start < 3) throw invalidDataBar();
                if (separator == end) return true;
                start = separator + 1;
                continue;
            }
            if (end - start < length) throw invalidDataBar();
            start += length;
        }
        return false;
    }

    private static IllegalArgumentException invalidDataBar() {
        return new IllegalArgumentException("invalid DataBar evidence");
    }

    /**
     * Snapshots a list without freezing or exposing caller storage.
     * @param <T> immutable element type
     * @param source nonnull source with nonnull elements
     * @return independent immutable list copy
     * @throws NullPointerException if the source or an element is null
     */
    static <T> List<T> immutableCopy(final List<T> source) {
        final ArrayList<T> copy = new ArrayList<T>(source.size());
        for (final T value : source) copy.add(Objects.requireNonNull(value));
        return Collections.unmodifiableList(copy);
    }
}
