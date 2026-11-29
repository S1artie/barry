// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry;

import de.firehead.barry.input.DecodeOptions;
import de.firehead.barry.input.LocalizationOptions;
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.input.symbologies.HanXinOptions;
import de.firehead.barry.input.symbologies.SymbologyOptions;
import de.firehead.barry.output.Barcode;
import de.firehead.barry.output.HanXinDetails;
import de.firehead.barry.symbologies.Symbology;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.Collections;
import java.util.EnumSet;
import java.util.List;
import java.util.Optional;
import org.junit.Test;

import static org.junit.Assert.*;

/** Exercises real JNI12 from module witnesses that need no runtime generator or fixture staging. */
public final class HanXinBoundaryTest {
    private static final int PITCH = 6;
    private static final int SIDE = 23;
    private static final int WIDTH = (SIDE + 8) * PITCH;
    // Frozen from the independent _hanxin_vectors.map_v1 fixture mapper, not the decoder:
    // Numeric 00012345, and ECI 26 / binary 00 FF / trailing ECI 26 and 3.
    private static final int[] NUMERIC = {
        0x7f457f, 0x400101, 0x5f017d, 0x500005, 0x574175, 0x570075, 0x570675, 0x003700,
        0x0a8100, 0x00b007, 0x780700, 0x000000, 0x000001, 0x2200f6, 0x0040a8, 0x004400,
        0x7f0475, 0x012075, 0x7d4175, 0x053405, 0x75707d, 0x754001, 0x75417f
    };
    private static final int[] OPAQUE = {
        0x7f357f, 0x402301, 0x5f147d, 0x507f05, 0x571875, 0x576b75, 0x571475, 0x006a00,
        0x0a9500, 0x2baaaa, 0x6c02b3, 0x3e9fb3, 0x55d565, 0x7aaabe, 0x0054a8, 0x002b00,
        0x7f3675, 0x014b75, 0x7d1675, 0x054105, 0x75147d, 0x756a01, 0x75547f
    };
    // BWIPP 3f2f6f3 tests/ps_tests/hanxin.ps.test: ^FNC1ABC^FNC112345678 debugbits.
    private static final int[] GS1 = {
        0x7f6b7f, 0x404501, 0x5f5c7d, 0x501705, 0x570275, 0x570d75, 0x574b75, 0x001f00,
        0x0ac1d5, 0x67a656, 0x1a1ef5, 0x47e045, 0x4ade08, 0x1f07c0, 0x55c1a8, 0x006a00,
        0x7f6975, 0x016875, 0x7d2e75, 0x055605, 0x75137d, 0x755301, 0x75497f
    };

    private static byte[] raster(final int[] modules) {
        final byte[] image = new byte[WIDTH * WIDTH];
        Arrays.fill(image, (byte) 255);
        for (int y = 0; y < SIDE; y++) {
            for (int x = 0; x < SIDE; x++) {
                if ((modules[y] >>> (SIDE - 1 - x) & 1) == 0) continue;
                for (int dy = 0; dy < PITCH; dy++) {
                    final int start = ((y + 4) * PITCH + dy) * WIDTH + (x + 4) * PITCH;
                    Arrays.fill(image, start, start + PITCH, (byte) 0);
                }
            }
        }
        return image;
    }

    private static Barcode onlyHanXin(final List<Barcode> records) {
        assertEquals(1, records.size());
        final Barcode barcode = records.get(0);
        assertSame(Symbology.HAN_XIN, barcode.getSymbology());
        return barcode;
    }

    /** Exact payload and ordered ECI survive other calls, snapshots and owner close. */
    @Test public void transportsOwnedIndependentTextAndControls() {
        final byte[] numeric = raster(NUMERIC);
        final byte[] opaque = raster(OPAQUE);
        final HanXinOptions family = HanXinOptions.defaults();
        final ScanOptions selected = ScanOptions.builder().symbologies(family).build();
        final Barcode retained;
        try (final Scanner scanner = new Scanner(); final RegionDecoder decoder = new RegionDecoder()) {
            final Barcode number = onlyHanXin(scanner.scanGray(numeric, WIDTH, WIDTH, WIDTH)
                    .getBarcodes());
            assertEquals(Optional.of("00012345"), number.getText());
            assertArrayEquals("00012345".getBytes(StandardCharsets.US_ASCII),
                    ((HanXinDetails) number.getDetails()).getPayloadBytes());
            retained = onlyHanXin(scanner.scanGray(opaque, WIDTH, WIDTH, WIDTH, selected).getBarcodes());
            final List<Region> regions = scanner.findRegionsGray(opaque, WIDTH, WIDTH, WIDTH,
                    LocalizationOptions.builder().symbologies(family).build()).getRegions();
            assertEquals(1, regions.size());
            final Barcode supplied = onlyHanXin(decoder.decodeRegionsGray(opaque, WIDTH, WIDTH, WIDTH,
                    Collections.singletonList(regions.get(0)),
                    DecodeOptions.builder().symbologies(family).build()).getBarcodes());
            assertOpaque(supplied);
            final Barcode gs1 = onlyHanXin(scanner.scanGray(raster(GS1), WIDTH, WIDTH, WIDTH,
                    selected).getBarcodes());
            final String gs1Text = "ABC\u001d12345678";
            assertEquals(Optional.of(gs1Text), gs1.getText());
            final HanXinDetails gs1Details = (HanXinDetails) gs1.getDetails();
            assertTrue(gs1Details.isGs1());
            assertArrayEquals(gs1Text.getBytes(StandardCharsets.US_ASCII),
                    gs1Details.getPayloadBytes());
            assertEquals(0, gs1Details.getEciControls().length);
            final ScanOptions excluded = ScanOptions.builder().symbologies(
                    EnumSet.complementOf(EnumSet.of(Symbology.HAN_XIN)).stream()
                        .map(SymbologyOptions::defaultsFor).toArray(SymbologyOptions[]::new)).build();
            assertTrue(scanner.scanGray(numeric, WIDTH, WIDTH, WIDTH, excluded).getBarcodes().isEmpty());
        }
        assertOpaque(retained);
        final HanXinDetails details = (HanXinDetails) retained.getDetails();
        details.getPayloadBytes()[1] = 0;
        details.getEciControls()[0] = null;
        assertOpaque(retained);
    }

    private static void assertOpaque(final Barcode barcode) {
        assertEquals(Optional.empty(), barcode.getText());
        final HanXinDetails details = (HanXinDetails) barcode.getDetails();
        assertFalse(details.isTextAvailable());
        assertArrayEquals(new byte[] {0, (byte) 255}, details.getPayloadBytes());
        assertEquals(1, details.getVersion());
        assertEquals(2, details.getLevel());
        assertEquals(1, details.getMask());
        assertEquals(0, details.getCorrectedCodewords());
        assertFalse(details.isGs1());
        final HanXinDetails.EciControl[] controls = details.getEciControls();
        assertEquals(3, controls.length);
        assertArrayEquals(new int[] {0, 2, 2},
                Arrays.stream(controls).mapToInt(HanXinDetails.EciControl::getByteOffset).toArray());
        assertArrayEquals(new int[] {26, 26, 3},
                Arrays.stream(controls).mapToInt(HanXinDetails.EciControl::getAssignment).toArray());
    }
}
