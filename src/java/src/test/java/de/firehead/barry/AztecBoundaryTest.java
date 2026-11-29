// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry;

import de.firehead.barry.symbologies.Symbology;
import static org.junit.Assert.*;

import de.firehead.barry.input.DecodeOptions;
import de.firehead.barry.input.ExecutionOptions;
import de.firehead.barry.input.LocalizationOptions;
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.input.SymbologySelection;
import de.firehead.barry.input.symbologies.AztecOptions;
import de.firehead.barry.input.symbologies.Code128Options;
import de.firehead.barry.input.symbologies.Code39Options;
import de.firehead.barry.input.symbologies.Code93Options;
import de.firehead.barry.input.symbologies.DataMatrixOptions;
import de.firehead.barry.input.symbologies.EanUpcOptions;
import de.firehead.barry.input.symbologies.ItfOptions;
import de.firehead.barry.input.symbologies.Pdf417Options;
import de.firehead.barry.input.symbologies.QrOptions;
import de.firehead.barry.internal.SelectionWords;
import de.firehead.barry.output.AztecDetails;
import de.firehead.barry.output.Barcode;
import de.firehead.barry.output.DecodingResult;
import de.firehead.barry.output.LocalizationResult;
import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.Collections;
import java.util.List;
import java.util.Optional;
import java.util.OptionalInt;
import org.junit.Test;

/** Renders independent Zint modules to exercise native image work and JNI conversion. */
public final class AztecBoundaryTest {
    private static final SymbologySelection AZTEC =
            SymbologySelection.builder().symbologies(AztecOptions.defaults()).build();
    private static final ExecutionOptions SINGLE_PARTICIPANT =
            ExecutionOptions.builder().maxParticipants(1).build();
    private static final byte[] BINARY = {0, (byte) 255, 65, 0};
    private static final byte[] ASCII = "BARRY42".getBytes(StandardCharsets.US_ASCII);

    /** Keeps a long result through smaller, control-bearing and non-Aztec calls and close. */
    @Test public void exactBytesAndControlsSurviveAllThreeOperationsAndReuse() throws Exception {
        final byte[] longBytes = new byte[768];
        for (int offset = 0; offset < longBytes.length; offset += BINARY.length)
            System.arraycopy(BINARY, 0, longBytes, offset, BINARY.length);
        final AztecDetails retained;
        try (final Scanner scanner = new Scanner(SINGLE_PARTICIPANT);
             final RegionDecoder decoder = new RegionDecoder(SINGLE_PARTICIPANT)) {
            assertTrue(scanner.getSupportedSymbologies().contains(Symbology.AZTEC));
            assertTrue(decoder.getSupportedSymbologies().contains(Symbology.AZTEC));
            final Frame full = frame("full-32");
            retained = exact(full.name, scan(scanner, full, Optional.of(AZTEC)),
                    longBytes, Optional.empty(), false, 32);
            final Frame binary = frame("compact-binary");
            assertEquals(0x2000, SelectionWords.wordsOf(AZTEC).enabledMask);
            exact(binary.name, scan(scanner, binary, Optional.empty()), BINARY, Optional.empty(), true, 1);
            exact(binary.name, decode(decoder, binary), BINARY, Optional.empty(), true, 1);
            final Frame text = frame("compact-text");
            exact(text.name, scan(scanner, text, Optional.empty()), ASCII, Optional.of("BARRY42"), true, 1);
            exact(text.name, decode(decoder, text), ASCII, Optional.of("BARRY42"), true, 1);
            localize(scanner, text);
            final Frame utf8 = frame("utf8");
            final AztecDetails eci = exact(utf8.name, decode(decoder, utf8),
                    new byte[] {(byte) 0xc3, (byte) 0xa9}, Optional.of("\u00e9"), true, 1);
            assertEci(eci, 0, 26);
            final Frame segmented = frame("segmented-eci");
            final AztecDetails segmentDetails = exact(segmented.name, decode(decoder, segmented),
                    new byte[] {(byte) 0xe9, (byte) 0xc3, (byte) 0xb1, 88},
                    Optional.of("\u00e9\u00f1X"), true, 4);
            assertEci(segmentDetails, 0, 3, 1, 26, 3, 3);
            final Frame unknown = frame("unknown-eci");
            assertEci(exact(unknown.name, decode(decoder, unknown), new byte[] {65, 66, 67},
                    Optional.empty(), false, 1), 0, 27);
            final Frame gs1 = frame("gs1");
            final String gs1Text = "10LOT\u001d21SER";
            assertTrue(exact(gs1.name, decode(decoder, gs1), gs1Text.getBytes(StandardCharsets.US_ASCII),
                    Optional.of(gs1Text), true, 4).isGs1());
            final Frame literal = frame("literal-gs");
            final String literalText = "\u001dLOT";
            assertFalse(exact(literal.name, decode(decoder, literal),
                    literalText.getBytes(StandardCharsets.US_ASCII), Optional.of(literalText), true, 2).isGs1());
            final Frame append = frame("append");
            final AztecDetails part = exact(append.name, decode(decoder, append), ASCII,
                    Optional.of("BARRY42"), true, 4);
            assertEquals(OptionalInt.of(1), part.getSequenceIndex());
            assertEquals(OptionalInt.of(4), part.getSequenceCount());
            final byte[] exposedId = part.getSequenceIdBytes().get();
            assertArrayEquals(new byte[] {73, 68, 52, 50}, exposedId);
            exposedId[0] = 0;
            assertArrayEquals(new byte[] {73, 68, 52, 50}, part.getSequenceIdBytes().get());
            final Frame initialization = frame("reader-compact");
            assertTrue(exact(initialization.name, decode(decoder, initialization),
                    ASCII, Optional.of("BARRY42"), true, 1).isReaderInitialization());
            final Frame repaired = frame("one-error");
            assertEquals(1, exact(repaired.name, decode(decoder, repaired),
                    ASCII, Optional.of("BARRY42"), true, 1).getCorrectedCodewords());
            final SymbologySelection withoutMatrixExtensions = SymbologySelection.builder()
                    .symbologies(Code128Options.defaults(), Code39Options.defaults(),
                            Code93Options.defaults(), QrOptions.defaults(), DataMatrixOptions.defaults(),
                            Pdf417Options.defaults(), EanUpcOptions.defaults(), ItfOptions.defaults())
                    .build();
            for (final Barcode record : scan(scanner, binary, Optional.of(withoutMatrixExtensions)))
                assertNotEquals(Symbology.AZTEC, record.getSymbology());
            assertTrue(scan(scanner, binary, Optional.of(SymbologySelection.defaults())).isEmpty());
            final ImageBoundaryTest.Fixture linear = ImageBoundaryTest.fixture(0);
            ImageBoundaryTest.only(scanner.scanGray(linear.pixels, linear.width, linear.height,
                    linear.width, ScanOptions.builder().symbologies(withoutMatrixExtensions).build()), linear);
            retained.getPayloadBytes()[1] = 0;
        }
        assertArrayEquals(longBytes, retained.getPayloadBytes());
        assertFalse(retained.getSequenceIndex().isPresent());
        assertFalse(retained.getSequenceCount().isPresent());
        assertFalse(retained.getSequenceIdBytes().isPresent());
        assertEquals(0, retained.getEciControls().length);
    }

    /** Localizing an intact finder does not imply successful payload correction or parsing. */
    @Test public void damagedBodyLocalizesButInvalidPayloadAndRuneNeverPublish() throws IOException {
        try (final Scanner scanner = new Scanner(SINGLE_PARTICIPANT);
             final RegionDecoder decoder = new RegionDecoder(SINGLE_PARTICIPANT)) {
            final Frame damaged = frame("beyond-radius");
            localize(scanner, damaged);
            assertTrue(scan(scanner, damaged, Optional.of(AZTEC)).isEmpty());
            assertTrue(decode(decoder, damaged).isEmpty());
            for (final String name : new String[] {"rune", "art", "truncated-binary", "reserved-flag"}) {
                final Frame frame = frame(name);
                assertTrue(name, scan(scanner, frame, Optional.of(AZTEC)).isEmpty());
                assertTrue(name, decode(decoder, frame).isEmpty());
            }
            final Frame clean = frame("full-1");
            localize(scanner, clean);
            exact(clean.name, scan(scanner, clean, Optional.of(AZTEC)), ASCII, Optional.of("BARRY42"), false, 1);
            exact(clean.name, decode(decoder, clean), ASCII, Optional.of("BARRY42"), false, 1);
        }
    }

    private static void assertEci(final AztecDetails details, final int... pairs) {
        final AztecDetails.EciControl[] controls = details.getEciControls();
        assertEquals(pairs.length, controls.length * 2);
        for (int i = 0; i < controls.length; i++) {
            assertEquals(pairs[2 * i], controls[i].getOffset());
            assertEquals(pairs[2 * i + 1], controls[i].getAssignment());
            controls[i] = null;
        }
        for (final AztecDetails.EciControl control : details.getEciControls()) assertNotNull(control);
    }

    private static AztecDetails exact(final String name, final List<Barcode> barcodes,
            final byte[] expected, final Optional<String> text, final boolean compact, final int layers) {
        Barcode found = null;
        for (final Barcode record : barcodes) {
            if (record.getSymbology() == Symbology.AZTEC) {
                assertNull(name, found);
                found = record;
            }
        }
        assertNotNull(name, found);
        assertEquals(name, text, found.getText());
        final AztecDetails details = (AztecDetails) found.getDetails();
        assertEquals(name, text.isPresent(), details.isTextAvailable());
        assertArrayEquals(name, expected, details.getPayloadBytes());
        assertEquals(name, compact, details.isCompact());
        assertEquals(name, layers, details.getLayers());
        assertTrue(name, details.getDataCodewords() > 0);
        assertEquals(name, 0, details.getModeCorrectedCodewords());
        return details;
    }

    private static List<Barcode> scan(final Scanner scanner, final Frame frame,
            final Optional<SymbologySelection> formats) {
        return scanner.scanGray(frame.pixels, frame.size, frame.size, frame.stride,
                ScanOptions.builder().symbologies(formats).build()).getBarcodes();
    }

    private static List<Barcode> decode(final RegionDecoder decoder, final Frame frame) {
        final DecodingResult result = decoder.decodeRegionsGray(frame.pixels, frame.size, frame.size,
                frame.stride, Collections.singletonList(frame.truth),
                DecodeOptions.builder().symbologies(AZTEC).build());
        assertEquals(0.0, result.getLocalizationMs(), 0.0);
        return result.getBarcodes();
    }

    private static void localize(final Scanner scanner, final Frame frame) {
        final LocalizationResult result = scanner.findRegionsGray(frame.pixels, frame.size, frame.size,
                frame.stride, LocalizationOptions.builder().symbologies(AZTEC).build());
        assertEquals(frame.name, 1, result.getRegions().size());
        final double iou = SupportedFormatsTest.iou(result.getRegions().get(0).getCorners(),
                frame.truth.getCorners());
        assertTrue(frame.name + " body IoU " + iou, iou >= 0.80);
    }

    private static Frame frame(final String name) throws IOException {
        final InputStream input = AztecBoundaryTest.class.getResourceAsStream("/fixtures/aztec/grid_vectors.rs");
        assertNotNull("independent Aztec modules", input);
        try (final BufferedReader reader = new BufferedReader(new InputStreamReader(input, StandardCharsets.US_ASCII))) {
            String line;
            while ((line = reader.readLine()) != null) {
                if (line.startsWith(name + " ")) {
                    final String[] fields = line.split(" ");
                    return new Frame(name, Integer.parseInt(fields[1]), fields[2]);
                }
            }
        }
        throw new AssertionError("Missing Aztec vector: " + name);
    }

    private static final class Frame {
        private final String name;
        private final byte[] pixels;
        private final int size;
        private final int stride;
        private final Region truth;

        private Frame(final String name, final int side, final String modules) {
            this.name = name;
            size = side > 100 ? 700 : 240;
            stride = size + 13;
            pixels = new byte[(size - 1) * stride + size];
            Arrays.fill(pixels, (byte) 255);
            final int pitch = side > 100 ? 4 : 8;
            final int start = (size - side * pitch) / 2;
            final int end = start + side * pitch;
            for (int bit = 0; bit < side * side; bit++) {
                final int nibble = Character.digit(modules.charAt(bit / 4), 16);
                if ((nibble & (8 >> (bit % 4))) == 0) continue;
                final int x = start + (bit % side) * pitch;
                final int y = start + (bit / side) * pitch;
                for (int row = y; row < y + pitch; row++)
                    Arrays.fill(pixels, row * stride + x, row * stride + x + pitch, (byte) 0);
            }
            truth = new Region(start, start, end, end,
                    new double[] {start, start, end, start, end, end, start, end});
        }
    }
}
