// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry;

import de.firehead.barry.symbologies.Symbology;
import de.firehead.barry.input.SymbologySelection;
import de.firehead.barry.internal.SelectionWords;
import de.firehead.barry.output.ExecutionInfo;
import java.nio.ByteBuffer;
import java.util.Collections;
import java.util.EnumSet;
import java.util.Optional;

import java.util.Set;
/** Platform-free image validation, grayscale arithmetic and execution snapshot conversion. */
final class FacadeSupport {

    private static final SelectionWords DEFAULT_SELECTION = new SelectionWords(
            SelectionWords.ALL_FAMILIES, SelectionWords.ALL_EAN_UPC, 0,
            SelectionWords.ALL_ITF, 0, -1, SelectionWords.ALL_QR, SelectionWords.ALL_PDF417,
            SelectionWords.ALL_DATA_BAR, 1);

    private static final Set<Symbology> SUPPORTED =
            Collections.unmodifiableSet(EnumSet.allOf(Symbology.class));

    static int resolveMask(final int mask, final int supported) {
        if ((mask & ~supported) != 0)
            throw new IllegalArgumentException(
                    "requested symbologies are unsupported by this native library");
        return mask;
    }

    static Set<Symbology> supported(final int mask) {
        if (mask != SelectionWords.ALL_FAMILIES)
            throw new UnsatisfiedLinkError(
                    "expected JNI capability mask " + SelectionWords.ALL_FAMILIES + ", got " + mask);
        return SUPPORTED;
    }

    private FacadeSupport() { }

    static SelectionWords selection(final Optional<SymbologySelection> requested) {
        return requested.isPresent() ? SelectionWords.wordsOf(requested.get()) : DEFAULT_SELECTION;
    }

    static void validateImage(final long length, final int width, final int height,
            final int stride) {
        if (width <= 0 || height <= 0 || width > 65535 || height > 65535
                || (long) width * height > 100_000_000L)
            throw new IllegalArgumentException("invalid image dimensions");
        if (stride < width) throw new IllegalArgumentException("invalid stride");
        if (length < (long) (height - 1) * stride + width)
            throw new IllegalArgumentException("image buffer too small");
    }

    static int validateArray(final byte[] data, final int offset, final int width,
            final int height, final int stride) {
        if (data == null || offset < 0 || offset > data.length)
            throw new IllegalArgumentException("image buffer too small");
        final int length = data.length - offset;
        validateImage(length, width, height, stride);
        return length;
    }

    static void validateBuffer(final ByteBuffer data, final int width, final int height,
            final int stride, final boolean allowArray) {
        validateImage(data == null ? -1 : data.remaining(), width, height, stride);
        // Raw public NIO calls require direct storage; a prepared platform plane can be array-backed.
        if (!data.isDirect() && !(allowArray && data.hasArray()))
            throw new IllegalArgumentException("a direct ByteBuffer is required");
    }

    /** Composites internally bounded unsigned sRGB channels over white, then rounds luminance. */
    static int gray(final int red, final int green, final int blue, final int alpha) {
        final int inverse = 255 * (255 - alpha) + 127;
        final int r = (red * alpha + inverse) / 255;
        final int g = (green * alpha + inverse) / 255;
        final int b = (blue * alpha + inverse) / 255;
        return (299 * r + 587 * g + 114 * b + 500) / 1000;
    }

    static ExecutionInfo executionInfo(final int[] facts) {
        if (facts == null || facts.length != 5)
            throw new IllegalStateException("invalid native execution facts");
        return ExecutionInfo.builder(facts[0], facts[1]).poolHelpers(facts[2])
                .participantsUsed(facts[3]).peakParticipants(facts[4]).build();
    }
}
