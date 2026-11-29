// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry;

import de.firehead.barry.symbologies.Pdf417Subtype;
import de.firehead.barry.symbologies.QrSubtype;
import de.firehead.barry.symbologies.Symbology;
import de.firehead.barry.input.DecodeOptions;
import de.firehead.barry.output.*;
import java.nio.ByteBuffer;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.List;
import java.util.Optional;
import java.util.OptionalInt;
import org.junit.Test;
import static org.junit.Assert.*;

/**
 * Independent frozen truth crosses actual decoder/JNI, including byte-only and UTF-16 boundaries.
 */
public class OwnedMetadataBoundaryTest {
    private static void dmEqual(final DataMatrixDetails a, final DataMatrixDetails b) {
        assertArrayEquals(a.getPayloadBytes(), b.getPayloadBytes());
        assertEquals(a.isTextAvailable(), b.isTextAvailable()); assertEquals(a.getRows(), b.getRows()); assertEquals(a.getColumns(), b.getColumns());
        assertEquals(a.getEci(), b.getEci()); assertEquals(a.isGs1(), b.isGs1()); assertEquals(a.getCorrectedCodewords(), b.getCorrectedCodewords());
        assertEquals(a.getMacro(), b.getMacro()); assertEquals(a.getSequenceIndex(), b.getSequenceIndex());
        assertEquals(a.getSequenceCount(), b.getSequenceCount()); assertEquals(a.getSequenceFileId(), b.getSequenceFileId());
        assertEquals(a.isReaderProgramming(), b.isReaderProgramming()); assertEquals(a.getFnc1Position(), b.getFnc1Position());
        assertEquals(a.getApplicationIndicator(), b.getApplicationIndicator());
    }
    private static Barcode check(final DecodingResult result, final ImageBoundaryTest.Fixture fixture) {
        final Barcode barcode = ImageBoundaryTest.only(result, fixture);
        assertEquals(0.0, result.getLocalizationMs(), 0.0);
        assertTrue(Double.isFinite(barcode.getFitError()));
        assertTrue(barcode.getRight() > barcode.getLeft()); assertTrue(barcode.getBottom() > barcode.getTop());
        for (final double coordinate : barcode.getCorners()) assertTrue(Double.isFinite(coordinate));
        if (fixture.symbology.equals("DATA_MATRIX")) {
            assertTrue(barcode.getDetails() instanceof DataMatrixDetails);
            final DataMatrixDetails dm = (DataMatrixDetails) barcode.getDetails();
            assertArrayEquals(fixture.payload, dm.getPayloadBytes());
            assertEquals(fixture.hasText, dm.isTextAvailable());
            assertEquals(fixture.rows, dm.getRows()); assertEquals(fixture.columns, dm.getColumns());
        } else {
            assertTrue(barcode.getDetails() instanceof QRDetails);
            final QRDetails qr = (QRDetails) barcode.getDetails();
            assertEquals(QrSubtype.MODEL_2, qr.getSubtype());
            assertEquals(fixture.qrVersion, qr.getVersion());
            assertEquals(fixture.qrErrorCorrection, qr.getErrorCorrection()); assertEquals(fixture.qrMask, qr.getMask());
            assertFalse(qr.getFnc1().isPresent());
            assertFalse(qr.getApplicationIndicator().isPresent());
            assertFalse(qr.getSequenceIndex().isPresent());
            assertFalse(qr.getSequenceCount().isPresent());
            assertFalse(qr.getSequenceParity().isPresent());
        }
        return barcode;
    }

    /**
     * Decodes independent edge fixtures through arrays and direct buffers, checking binary-only
     * Data Matrix bytes, embedded NUL and supplementary Unicode. Repeated short, empty and deadline
     * calls must not corrupt retained metadata, geometry or payload after close.
     */
    @Test public void binaryNulUnicodeAndLongToShortRemainOwnedAcrossReuseAndClose() throws Exception {
        final List<ImageBoundaryTest.Fixture> fixtures = new ArrayList<ImageBoundaryTest.Fixture>();
        final List<DecodingResult> retained = new ArrayList<DecodingResult>();
        final List<double[]> originalCorners = new ArrayList<double[]>();
        try (final RegionDecoder decoder = new RegionDecoder()) {
            for (int i = 0; i < 4; i++) {
                final ImageBoundaryTest.Fixture fixture = ImageBoundaryTest.fixture("edges", i);
                fixtures.add(fixture);
                final byte[] before = fixture.pixels.clone();
                final DecodingResult array = decoder.decodeRegionsGray(fixture.pixels, fixture.width, fixture.height,
                        fixture.width, Collections.singletonList(fixture.region));
                final Barcode a = check(array, fixture);
                final ByteBuffer buffer = ByteBuffer.allocateDirect(fixture.pixels.length + 19);
                buffer.position(11); buffer.put(fixture.pixels); buffer.limit(buffer.position()); buffer.position(11);
                final ByteBuffer input = buffer.asReadOnlyBuffer();
                final int position = input.position(), limit = input.limit();
                final Region unread = Region.fromCorners(new double[] {-4, -1, 8, 0, 8, 10, 0, 10},
                        fixture.width, fixture.height);
                final Region readable = Region.fromCorners(fixture.region.getCorners(),
                        fixture.width, fixture.height);
                final DecodingResult direct = decoder.decodeRegionsGray(input, fixture.width, fixture.height,
                        fixture.width, Arrays.asList(unread, readable));
                final Barcode b = check(direct, fixture);
                assertArrayEquals(a.getCorners(), b.getCorners(), 0.0);
                if (a.getDetails() instanceof DataMatrixDetails) {
                    dmEqual((DataMatrixDetails) a.getDetails(), (DataMatrixDetails) b.getDetails());
                }
                else {
                    assertEquals(((QRDetails) a.getDetails()).getSubtype(),
                            ((QRDetails) b.getDetails()).getSubtype());
                    assertEquals(((QRDetails) a.getDetails()).getCorrectedCodewords(), ((QRDetails) b.getDetails()).getCorrectedCodewords());
                    assertEquals(((QRDetails) a.getDetails()).getVersion(), ((QRDetails) b.getDetails()).getVersion());
                    assertEquals(((QRDetails) a.getDetails()).getErrorCorrection(), ((QRDetails) b.getDetails()).getErrorCorrection());
                    assertEquals(((QRDetails) a.getDetails()).getMask(), ((QRDetails) b.getDetails()).getMask());
                }
                assertEquals(position, input.position()); assertEquals(limit, input.limit());
                assertArrayEquals(before, fixture.pixels);
                final byte[] after = new byte[fixture.pixels.length]; input.duplicate().get(after); assertArrayEquals(before, after);
                retained.add(array); originalCorners.add(a.getCorners());
                for (int previous = 0; previous < retained.size(); previous++) check(retained.get(previous), fixtures.get(previous));
            }
            assertTrue(fixtures.get(0).payload.length >= 128);
            assertTrue(fixtures.get(1).text.indexOf('\0') >= 0);
            assertFalse(fixtures.get(2).hasText); assertEquals("", fixtures.get(2).text);
            final String unicode = fixtures.get(3).text;
            assertTrue(unicode.indexOf('\0') >= 0);
            assertTrue(unicode.codePointCount(0, unicode.length()) < unicode.length());
            // Subsequent empty and deadline results cannot retain any old record.
            final ImageBoundaryTest.Fixture last = fixtures.get(3);
            assertTrue(decoder.decodeRegionsGray(last.pixels, last.width, last.height, last.width,
                    Collections.<Region>emptyList()).getBarcodes().isEmpty());
            final DecodingResult deadline = decoder.decodeRegionsGray(last.pixels, last.width, last.height, last.width,
                    Collections.singletonList(last.region),
                    DecodeOptions.builder().budgetMs(1).build());
            assertFalse(deadline.isComplete());
            assertEquals(Optional.of(LocalizationStop.DEADLINE), deadline.getStopReason());
            assertTrue(deadline.getBarcodes().isEmpty());
        }
        for (int i = 0; i < retained.size(); i++) {
            final Barcode barcode = check(retained.get(i), fixtures.get(i));
            assertArrayEquals(originalCorners.get(i), barcode.getCorners(), 0.0);
            final double[] mutable = barcode.getCorners(); mutable[0] += 500;
            assertArrayEquals(originalCorners.get(i), barcode.getCorners(), 0.0);
            if (barcode.getDetails() instanceof ExactPayloadDetails) {
                final ExactPayloadDetails details = (ExactPayloadDetails) barcode.getDetails();
                final byte[] mutablePayload = details.getPayloadBytes();
                mutablePayload[0] ^= 0x7f;
                assertArrayEquals(fixtures.get(i).payload, details.getPayloadBytes());
            }
            try { retained.get(i).getBarcodes().add(barcode); fail("mutable list"); } catch (final UnsupportedOperationException expected) { }
        }
    }

    /** PDF payload, ECI ordering and Macro raw fields stay independent of caller mutations. */
    @Test public void pdfBinaryControlsAndMacroRemainOwned() {
        final byte[] bytes = {0, (byte) 255, (byte) 233, 0};
        final Pdf417Details.EciControl[] controls = {
            Pdf417Details.EciControl.builder(0, 927, 26).build(),
            Pdf417Details.EciControl.builder(1, 926, 900).build(),
            Pdf417Details.EciControl.builder(4, 925, 811799).build()
        };
        final int[] optional = {923, 0, 12, 34};
        final Pdf417Details.MacroDetails macro = Pdf417Details.MacroDetails.builder(99998, "000899")
                .lastSegment(true).optionalFields(optional).build();
        final Pdf417Details pdf = Pdf417Details.builder(bytes, Pdf417Details.Variant.COMPACT, 6, 4)
                .errorCorrectionLevel(OptionalInt.of(2)).errorCorrectionCodewords(8).correctedCodewords(8)
                .eci(OptionalInt.of(26)).eciControls(controls).readerInitialization(true)
                .macroDetails(Optional.of(macro)).build();
        bytes[0] = 99; controls[0] = null; optional[2] = 99;
        final byte[] exposed = pdf.getPayloadBytes(); exposed[1] = 0;
        final Pdf417Details.EciControl[] exposedControls = pdf.getEciControls();
        exposedControls[0] = null;
        final int[] exposedWords = macro.getOptionalFields(); exposedWords[2] = 99;
        assertArrayEquals(new byte[]{0, (byte) 255, (byte) 233, 0}, pdf.getPayloadBytes());
        assertEquals(927, pdf.getEciControls()[0].getControl());
        assertEquals(926, pdf.getEciControls()[1].getControl());
        assertEquals(811799, pdf.getEciControls()[2].getAssignment());
        assertEquals("000899", macro.getFileId());
        assertArrayEquals(new int[]{923, 0, 12, 34}, macro.getOptionalFields());
    }

    /** Contradictory layout/charset/order and unavailable text cannot be valid results. */
    @Test public void pdfMetadataRejectsContradictoryEvidence() {
        assertThrows(IllegalArgumentException.class, () ->
                Pdf417Details.builder(new byte[4], Pdf417Details.Variant.FULL, 6, 4)
                        .errorCorrectionLevel(OptionalInt.of(0)).errorCorrectionCodewords(8).build());
        assertThrows(IllegalArgumentException.class, () ->
                Pdf417Details.builder(new byte[4], Pdf417Details.Variant.FULL, 6, 4)
                        .errorCorrectionLevel(OptionalInt.of(2)).errorCorrectionCodewords(8)
                        .eci(OptionalInt.of(26))
                        .eciControls(new Pdf417Details.EciControl[]{
                            Pdf417Details.EciControl.builder(3, 927, 3).build(),
                            Pdf417Details.EciControl.builder(2, 927, 26).build()}).build());
        assertThrows(IllegalArgumentException.class, () ->
                Pdf417Details.builder(new byte[4], Pdf417Details.Variant.FULL, 6, 4)
                        .errorCorrectionLevel(OptionalInt.of(2)).errorCorrectionCodewords(8)
                        .eci(OptionalInt.of(26))
                        .eciControls(new Pdf417Details.EciControl[]{
                            Pdf417Details.EciControl.builder(0, 927, 3).build()}).build());
        assertThrows(IllegalArgumentException.class, () ->
                Pdf417Details.builder(new byte[4], Pdf417Details.Variant.FULL, 6, 4)
                        .textAvailable(true).errorCorrectionLevel(OptionalInt.of(2))
                        .errorCorrectionCodewords(8)
                        .eciControls(new Pdf417Details.EciControl[]{
                            Pdf417Details.EciControl.builder(0, 926, 900).build()}).build());
        assertThrows(IllegalArgumentException.class, () ->
                Pdf417Details.MacroDetails.builder(0, "900").build());
        final Pdf417Details micro = Pdf417Details.builder(new byte[]{0},
                Pdf417Details.Variant.MICRO, 44, 4).errorCorrectionCodewords(50).build();
        final double[] corners = {0, 0, 10, 0, 10, 10, 0, 10};
        final Barcode result = Barcode.builder(Symbology.PDF417, micro)
                .bounds(0, 0, 10, 10).corners(corners).build();
        assertSame(micro, result.getDetails());
        assertEquals(Pdf417Subtype.MICROPDF417, micro.getSubtype());
        assertThrows(IllegalArgumentException.class, () ->
                Barcode.builder(Symbology.PDF417, micro).text(Optional.of("not available"))
                        .bounds(0, 0, 10, 10).corners(corners).build());
    }
}
