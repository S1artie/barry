// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.gui;

import de.firehead.barry.symbologies.EanUpcSubtype;
import de.firehead.barry.symbologies.ItfSubtype;
import de.firehead.barry.symbologies.QrSubtype;
import de.firehead.barry.Region;
import de.firehead.barry.symbologies.Symbology;
import de.firehead.barry.output.AztecDetails;
import de.firehead.barry.output.Barcode;
import de.firehead.barry.output.DataBarDetails;
import de.firehead.barry.output.DataMatrixDetails;
import de.firehead.barry.output.DecodingResult;
import de.firehead.barry.output.DotCodeDetails;
import de.firehead.barry.output.HanXinDetails;
import de.firehead.barry.output.EanUpcDetails;
import de.firehead.barry.output.ExecutionInfo;
import de.firehead.barry.output.ItfDetails;
import de.firehead.barry.output.LinearDetails;
import de.firehead.barry.output.LocalizationResult;
import de.firehead.barry.output.LocalizationStop;
import de.firehead.barry.output.MaxiCodeDetails;
import de.firehead.barry.output.Pdf417Details;
import de.firehead.barry.output.QRDetails;
import java.util.Collections;
import java.util.Optional;
import java.util.OptionalInt;
import org.junit.Test;
import static org.junit.Assert.*;

/** Presentation controls, not fabricated inference acceptance. */
public final class ResultPresentationTest {
    /** Keeps unavailable Data Matrix text distinct from exact counted binary payload. */
    @Test public void byteOnlyDmNeverBecomesInventedText() {
        final DataMatrixDetails dm = DataMatrixDetails.builder(new byte[]{0, (byte) 255, 65},
            10, 10).build();
        final double[] corners = {0, 0, 10, 0, 10, 10, 0, 10};
        final Barcode barcode = Barcode.builder(Symbology.DATA_MATRIX, dm)
            .bounds(0, 0, 10, 10).corners(corners).build();
        final DecodingResult result = DecodingResult.builder(false, Optional.of(LocalizationStop.DEADLINE),
            execution()).barcodes(Collections.singletonList(barcode)).elapsedMs(5)
            .localizationMs(2).build();
        final ResultPresentation p = new ResultPresentation(AnalysisWorker.Outcome.decoding(result, 6));
        assertEquals("DATA_MATRIX\n(Text unavailable)", p.summary);
        assertTrue(p.text.contains("Partial / incomplete; stop: DEADLINE"));
        assertTrue(p.text.contains("Text available: false"));
        assertFalse(p.text.contains("Text (literal)"));
        assertFalse(p.text.contains("Votes/scanlines:"));
        assertTrue(p.text.contains("Exact binary length: 3 bytes"));
        assertTrue(p.text.contains("Hex: 00 FF 41"));
        assertTrue(p.text.contains("Unsigned bytes: 0,255,65"));
        assertTrue(p.text.indexOf("Unsigned bytes:") < p.text.indexOf(p.completion));
        assertTrue(p.text.contains("ECI: -1; GS1: false"));
        assertArrayEquals(corners, p.polygons.get(0), 0);
    }

    /** Empty describes the returned list, not the absence of a symbol in the scene. */
    @Test public void emptyOutcomesKeepCompletionSeparateFromRecordCount() {
        for (final LocalizationStop stop : new LocalizationStop[]{LocalizationStop.COMPLETE, LocalizationStop.DEADLINE}) {
            final DecodingResult result = DecodingResult.builder(stop == LocalizationStop.COMPLETE,
                    stop, execution()).build();
            final ResultPresentation shown = new ResultPresentation(AnalysisWorker.Outcome.decoding(result, 0));
            assertTrue(shown.text.startsWith("Decoded barcodes: 0\n"));
            assertEquals(stop == LocalizationStop.COMPLETE ? "Complete; stop: COMPLETE"
                    : "Partial / incomplete; stop: DEADLINE", shown.completion);
            assertTrue(shown.polygons.isEmpty());
        }
    }

    /** Shows actual linear evidence without inventing it for matrix families. */
    @Test public void evidenceIsLinearOnlyAndQrKeepsEmptyAvailableText() {
        final double[] corners = {0, 0, 10, 0, 10, 10, 0, 10};
        final ResultPresentation linear = present(Barcode.builder(Symbology.CODE_128,
            LinearDetails.builder(3, 5).build()).text(Optional.of("A")).corners(corners).build());
        assertTrue(linear.text.contains("Votes/scanlines: 3/5"));
        assertTrue(linear.text.contains("Text available: true"));
        final QRDetails details = QRDetails.builder(QrSubtype.MODEL_2, 1, "L", 0)
            .fnc1(OptionalInt.of(2)).applicationIndicator(OptionalInt.of(0))
            .sequenceIndex(OptionalInt.of(0)).sequenceCount(OptionalInt.of(1))
            .sequenceParity(OptionalInt.of(0)).build();
        final ResultPresentation qr = present(Barcode.builder(Symbology.QR_CODE, details)
            .corners(corners).build());
        assertEquals("QR Code\n(Empty text)", qr.summary);
        assertFalse(qr.text.contains("Votes/scanlines:"));
        assertTrue(qr.text.contains("Text available: true"));
        assertFalse(qr.text.contains("Exact binary length"));
        assertTrue(qr.text.contains("Text (literal):\n\n"));
        assertTrue(qr.text.contains("Text (escaped): \"\"\n"));
        assertTrue(qr.text.contains("QR subtype: MODEL_2"));
        assertTrue(qr.text.contains("QR version: 1; EC: L; mask: 0"));
        assertTrue(qr.text.contains("FNC1: 2; application indicator: 0; sequence index/count/parity: 0/1/0"));
    }

    /** A Micro QR result keeps its model header separate from the exact copyable text. */
    @Test public void microQrShowsItsObservedSubtype() {
        final QRDetails details = QRDetails.builder(QrSubtype.MICRO_QR, 1, "DETECTION_ONLY", 0)
                .build();
        final ResultPresentation printed = present(Barcode.builder(Symbology.QR_CODE, details)
                .text(Optional.of("12345")).corners(new double[]{0, 0, 10, 0, 10, 10, 0, 10})
                .build());
        assertEquals("QR Code\n12345", printed.summary);
        assertTrue(printed.text.contains("#1 QR Code"));
        assertTrue(printed.text.contains("QR subtype: MICRO_QR\nQR version: 1; EC: DETECTION_ONLY"));
        assertEquals("12345", printed.copyableTexts.get(0).getText());
    }

    /** Preserves PDF binary bytes, ECI offsets and Macro identifiers and raw optional words. */
    @Test public void pdfBinaryEciAndMacroRemainVisibleWithoutLineEvidence() {
        final Pdf417Details.MacroDetails macro = Pdf417Details.MacroDetails.builder(2, "007042")
            .lastSegment(true).optionalFields(new int[]{0, 928}).build();
        final Pdf417Details pdf = Pdf417Details.builder(new byte[]{0, (byte) 255, 65},
            Pdf417Details.Variant.FULL, 3, 2).errorCorrectionLevel(OptionalInt.of(0))
            .errorCorrectionCodewords(2).eci(OptionalInt.of(26))
            .eciControls(new Pdf417Details.EciControl[]{Pdf417Details.EciControl.builder(1, 927, 26).build()})
            .readerInitialization(true).macroDetails(Optional.of(macro)).build();
        final ResultPresentation p = present(Barcode.builder(Symbology.PDF417, pdf)
            .corners(new double[] {0, 0, 10, 0, 10, 10, 0, 10}).build());
        assertFalse(p.text.contains("Votes/scanlines:"));
        assertFalse(p.text.contains("Text (literal)"));
        assertTrue(p.text.contains("Text available: false"));
        assertTrue(p.text.contains("Hex: 00 FF 41"));
        assertTrue(p.text.contains("Unsigned bytes: 0,255,65"));
        assertTrue(p.text.contains("PDF subtype: STANDARD"));
        assertTrue(p.text.contains("PDF variant: FULL"));
        assertTrue(p.text.contains("EC level/parity/corrected: 0/2/0"));
        assertTrue(p.text.contains("ECI: 26; reader initialization: true"));
        assertTrue(p.text.contains("ECI byte offset/control/assignment: 1/927/26"));
        assertTrue(p.text.contains("Macro segment/file/last: 2/007042/true"));
        assertTrue(p.text.contains("raw optional words: [0, 928]"));
        assertTrue(p.copyableTexts.isEmpty());
    }

    /** Keeps PDF417 Compact and Micro observations distinct from their subtype selections. */
    @Test public void pdfSubtypeDoesNotReplaceThePhysicalVariant() {
        final double[] corners = {0, 0, 10, 0, 10, 10, 0, 10};
        final Pdf417Details compact = Pdf417Details.builder(new byte[]{65},
                Pdf417Details.Variant.COMPACT, 3, 2).textAvailable(true)
                .errorCorrectionLevel(OptionalInt.of(0)).errorCorrectionCodewords(2).build();
        final ResultPresentation standard = present(Barcode.builder(Symbology.PDF417, compact)
                .text(Optional.of("A")).corners(corners).build());
        assertTrue(standard.text.contains("PDF subtype: STANDARD\nPDF variant: COMPACT"));
        assertEquals("A", standard.copyableTexts.get(0).getText());
        final Pdf417Details micro = Pdf417Details.builder(new byte[]{65},
                Pdf417Details.Variant.MICRO, 11, 1).errorCorrectionCodewords(7).build();
        final ResultPresentation printed = present(Barcode.builder(Symbology.PDF417, micro)
                .corners(corners).build());
        assertTrue(printed.text.contains("#1 PDF417"));
        assertTrue(printed.text.contains("PDF subtype: MICROPDF417\nPDF variant: MICRO"));
        assertTrue(printed.copyableTexts.isEmpty());
    }

    /** Renders byte-only Aztec and independent append/ECI metadata without guessed text. */
    @Test public void aztecBinaryHexAndAppendAreDisplayedSeparately() {
        final AztecDetails details = AztecDetails.builder(new byte[] {0, (byte) 255, 65, 0},
                true, 1, 7).textAvailable(false).sequenceIndex(OptionalInt.of(1))
                .sequenceCount(OptionalInt.of(2)).sequenceIdBytes(Optional.of(new byte[] {73, 68}))
                .eciControls(new AztecDetails.EciControl[] {AztecDetails.EciControl.builder(0, 27).build()})
                .build();
        final double[] corners = {0, 0, 10, 0, 10, 10, 0, 10};
        final ResultPresentation p = present(Barcode.builder(Symbology.AZTEC, details)
                .corners(corners).build());
        assertTrue(p.text.contains("Hex: 00 FF 41 00"));
        assertTrue(p.text.contains("Aztec variant: Compact; layers: 1"));
        assertTrue(p.text.contains("ECI byte offset/assignment: 0/27"));
        assertTrue(p.text.contains("append index/count: 1/2"));
        assertTrue(p.text.contains("Hex: 49 44"));
        assertFalse(p.text.contains("Text (literal)"));
        assertFalse(p.text.contains("Votes/scanlines:"));
        assertArrayEquals(corners, p.polygons.get(0), 0);
    }

    /** Keeps exact carrier fields and inert scanner-programming metadata separate from text. */
    @Test public void maxicodeCarrierAndProgrammingDataStayTyped() {
        final MaxiCodeDetails carrier = MaxiCodeDetails.builder(new byte[] {65, 29, 66}, 2)
                .postalCode(Optional.of("001234567")).countryCode(Optional.of("840"))
                .serviceClass(Optional.of("007")).build();
        final ResultPresentation parcel = present(Barcode.builder(Symbology.MAXICODE, carrier)
                .text(Optional.of("A\u001dB")).corners(new double[] {0, 0, 10, 0, 10, 10, 0, 10}).build());
        assertTrue(parcel.text.contains("#1 MaxiCode"));
        assertTrue(parcel.text.contains("MaxiCode mode: 2"));
        assertTrue(parcel.text.contains("Postal code: \"001234567\"; country code: 840; service class: 007"));
        assertTrue(parcel.text.contains("Hex: 41 1D 42"));
        final MaxiCodeDetails programming = MaxiCodeDetails.builder(new byte[] {0, (byte) 255}, 6)
                .textAvailable(false).sequenceIndex(OptionalInt.of(1)).sequenceCount(OptionalInt.of(2))
                .eciControls(new MaxiCodeDetails.EciControl[] {MaxiCodeDetails.EciControl.builder(0, 900).build()})
                .secondaryCorrectedCodewords(1).build();
        final ResultPresentation data = present(Barcode.builder(Symbology.MAXICODE, programming)
                .corners(new double[] {0, 0, 10, 0, 10, 10, 0, 10}).build());
        assertTrue(data.text.contains("MaxiCode mode: 6 (scanner-programming data)"));
        assertTrue(data.text.contains("Hex: 00 FF"));
        assertTrue(data.text.contains("Corrected primary/secondary codewords: 0/1"));
        assertTrue(data.text.contains("append index/count: 1/2"));
        assertTrue(data.text.contains("ECI byte offset/assignment: 0/900"));
        assertFalse(data.text.contains("Postal code:"));
        assertFalse(data.text.contains("Text (literal)"));
    }

    /** DotCode labels, exact bytes and copied text do not depend on display escaping. */
    @Test public void dotCodeTextAndOpaqueBytesStayDistinct() {
        final double[] corners = {0, 0, 10, 0, 10, 10, 0, 10};
        final DotCodeDetails ascii = DotCodeDetails.builder(new byte[] {65, 29, 0}, 15, 16, 3)
                .gs1(true).build();
        final String value = "A\u001d\0";
        final ResultPresentation printed = present(Barcode.builder(Symbology.DOTCODE, ascii)
                .text(Optional.of(value)).corners(corners).build());
        assertEquals("DotCode", ResultPresentation.formatLabel(Symbology.DOTCODE));
        assertTrue(printed.text.contains("Text (visible): \"A<GS>\\u0000\""));
        assertTrue(printed.text.contains("Hex: 41 1D 00"));
        assertTrue(printed.text.contains("DotCode rows/columns: 15/16; mask: 3"));
        assertTrue(printed.text.contains("GS1: true"));
        assertEquals(value, printed.copyableTexts.get(0).getText());
        assertEquals("#1 DotCode", printed.copyableTexts.get(0).toString());

        final DotCodeDetails opaque = DotCodeDetails.builder(new byte[] {0, (byte) 255, 65, 0},
                15, 16, 0).readerProgramming(true).textAvailable(false).eciControls(
                    new AztecDetails.EciControl[] {AztecDetails.EciControl.builder(0, 899).build()})
                .build();
        final ResultPresentation binary = present(Barcode.builder(Symbology.DOTCODE, opaque)
                .corners(corners).build());
        assertTrue(binary.text.contains("Text available: false"));
        assertTrue(binary.text.contains("Hex: 00 FF 41 00"));
        assertTrue(binary.text.contains("reader programming: true"));
        assertTrue(binary.text.contains("ECI byte offset/assignment: 0/899"));
        assertFalse(binary.text.contains("Text (literal)"));
        assertFalse(binary.text.contains("Votes/scanlines:"));
        assertTrue(binary.copyableTexts.isEmpty());
    }

    /** Shows exact Han Xin octets without mistaking opaque data for copyable text. */
    @Test public void hanXinPresentsOpaqueBytesAndTrailingControlsInEncodedOrder() {
        final HanXinDetails details = HanXinDetails.builder(new byte[] {0, (byte) 255}, 3, 2, 1)
                .textAvailable(false).correctedCodewords(1)
                .eciControls(new HanXinDetails.EciControl[] {
                    new HanXinDetails.EciControl(2, 26), new HanXinDetails.EciControl(2, 3)
                }).build();
        final ResultPresentation shown = present(Barcode.builder(Symbology.HAN_XIN, details)
                .corners(new double[] {0, 0, 10, 0, 10, 10, 0, 10}).build());
        assertTrue(shown.text.contains("#1 Han Xin Code"));
        assertTrue(shown.text.contains("Hex: 00 FF"));
        assertTrue(shown.text.contains("Han Xin version/level: 3/2; mask: 1; corrected codewords: 1"));
        assertTrue(shown.text.contains("ECI byte offset/assignment: 2/26\nECI byte offset/assignment: 2/3"));
        assertTrue(shown.copyableTexts.isEmpty());
    }

    /** Shows the certified suffix separately without changing copied text or native geometry. */
    @Test public void retailPresentationKeepsCombinedTextAndSubtype() {
        final double[] corners = {0, 0, 10, 0, 10, 10, 0, 10};
        final String primary = "4006381333931";
        final String value = primary + "05";
        final ResultPresentation attached = present(Barcode.builder(Symbology.EAN_UPC,
                EanUpcDetails.builder(EanUpcSubtype.EAN_13, 3, 5).supplement("05").build())
                .text(Optional.of(value)).corners(corners).build());
        assertTrue(attached.text.contains("#1 EAN/UPC"));
        assertTrue(attached.text.contains("Text (literal):\n" + value));
        assertTrue(attached.text.contains("Subtype: EAN-13\nSupplement: 05"));
        assertTrue(attached.text.contains("Votes/scanlines: 3/5"));
        assertEquals(value, attached.copyableTexts.get(0).getText());
        assertArrayEquals(corners, attached.polygons.get(0), 0);
        final ResultPresentation bare = present(Barcode.builder(Symbology.EAN_UPC,
                EanUpcDetails.builder(EanUpcSubtype.EAN_13, 3, 5).build())
                .text(Optional.of(primary)).corners(corners).build());
        assertTrue(bare.text.contains("Subtype: EAN-13\nSupplement: None"));
        assertEquals(primary, bare.copyableTexts.get(0).getText());
    }

    /** ITF displays the typed physical subtype while copy preserves the literal digit string. */
    @Test public void itfPresentationKeepsExactLeadingZeroDigitsAndPhysicalEvidence() {
        final String value = "00123";
        final double[] corners = {0, 0, 10, 0, 10, 10, 0, 10};
        final ResultPresentation printed = present(Barcode.builder(Symbology.ITF,
                ItfDetails.builder(ItfSubtype.IATA_2_OF_5, 3, 5).build())
                .text(Optional.of(value)).corners(corners).build());
        assertTrue(printed.text.contains("#1 ITF — IATA 2 of 5"));
        assertTrue(printed.text.contains("Text (literal):\n00123"));
        assertTrue(printed.text.contains("Votes/scanlines: 3/5"));
        assertEquals("#1 ITF — IATA 2 of 5", printed.copyableTexts.get(0).toString());
        assertEquals(value, printed.copyableTexts.get(0).getText());
        assertArrayEquals(corners, printed.polygons.get(0), 0);
    }

    /** Shows layout and verified CC-B while keeping visible and clipboard text distinct. */
    @Test public void dataBarCompositeKeepsExactTextAndSeparatePacket() {
        final String value = "10ABC\u001d21123";
        final DataBarDetails details = DataBarDetails.builder(DataBarDetails.Layout.EXPANDED, 1,
            DataBarDetails.Linkage.CC_B, 5).secondaryOffset(OptionalInt.of(6))
            .extraPackets(Collections.singletonList(
                DataBarDetails.Packet.builder("]e2", new byte[]{0, (byte) 255}).build()))
            .votes(3).scanlines(5).build();
        final ResultPresentation p = present(Barcode.builder(Symbology.GS1_DATABAR, details)
            .text(Optional.of(value)).corners(new double[]{0, 0, 10, 0, 10, 10, 0, 10}).build());
        assertTrue(p.text.contains("#1 GS1 DataBar"));
        assertTrue(p.text.contains("DataBar layout: EXPANDED; primary data rows: 1\nCC-B"));
        assertTrue(p.text.contains("10ABC<GS>21123"));
        assertTrue(p.text.contains("Primary byte length: 5\nSecondary byte offset: 6"));
        assertTrue(p.text.contains("Votes/scanlines: 3/5"));
        assertTrue(p.text.contains("Additional packet ]e2 — Exact binary length: 2 bytes\nHex: 00 FF"));
        assertFalse(p.text.contains("Linked component unread"));
        assertEquals(1, p.copyableTexts.size());
        assertEquals(value, p.copyableTexts.get(0).getText());
    }

    /** Warns about unread linkage without implying a missing payload or a complete composite. */
    @Test public void dataBarUnreadCompositeDisplaysOnlyVerifiedPrimary() {
        final String primary = "0113112345678906";
        final DataBarDetails details = DataBarDetails.builder(DataBarDetails.Layout.LIMITED, 1,
            DataBarDetails.Linkage.LINKED_UNREAD, 16).build();
        final ResultPresentation p = present(Barcode.builder(Symbology.GS1_DATABAR, details)
            .text(Optional.of(primary)).corners(new double[]{0, 0, 10, 0, 10, 10, 0, 10}).build());
        assertTrue(p.text.contains("Linked component unread — primary only"));
        assertTrue(p.text.contains("Text (visible):\n" + primary));
        assertFalse(p.text.contains("CC-A"));
        assertFalse(p.text.contains("CC-B"));
        assertFalse(p.text.contains("Secondary byte offset"));
        assertFalse(p.text.contains("Additional packet"));
        assertEquals(primary, p.copyableTexts.get(0).getText());
    }

    /** Preserves both ambiguous DataBar labels instead of naming a requested physical subtype. */
    @Test public void dataBarAmbiguityStaysVisibleWithoutChangingCopy() {
        final String primary = "0113112345678906";
        final double[] corners = {0, 0, 10, 0, 10, 10, 0, 10};
        final DataBarDetails.Layout[] layouts = {DataBarDetails.Layout.OMNIDIRECTIONAL_OR_TRUNCATED,
                DataBarDetails.Layout.STACKED_UNSPECIFIED};
        for (int i = 0; i < layouts.length; i++) {
            final DataBarDetails details = DataBarDetails
                    .builder(layouts[i], i + 1, DataBarDetails.Linkage.STANDALONE, 16).build();
            final ResultPresentation printed = present(Barcode.builder(Symbology.GS1_DATABAR, details)
                    .text(Optional.of(primary)).corners(corners).build());
            assertTrue(printed.text.contains("DataBar layout: " + layouts[i] + ";"));
            assertEquals(primary, printed.copyableTexts.get(0).getText());
        }
    }

    /** Keeps localization geometry-only and retains the fitted, non-axis-aligned quad. */
    @Test public void localizationHasNoDecodedPayloadAndKeepsFittedQuad() {
        final double[] corners = {1, 2, 9, 3, 8, 7, 0, 6};
        final LocalizationResult result = LocalizationResult.builder(true, Optional.empty(), execution())
            .regions(Collections.singletonList(new Region(0, 2, 9, 7, corners)))
            .elapsedMs(4).build();
        final ResultPresentation p = new ResultPresentation(AnalysisWorker.Outcome.localization(result, 5));
        assertEquals("Complete; stop: Not present", p.completion);
        assertTrue(p.text.indexOf("Fitted corners:") < p.text.indexOf(p.completion));
        assertTrue(p.text.contains("geometry only; no decoding performed"));
        assertFalse(p.text.contains("Text available"));
        assertTrue(p.copyableTexts.isEmpty());
        assertArrayEquals(corners, p.polygons.get(0), 0);
    }

    /** Exposes control characters without replacing printable supplementary Unicode. */
    @Test public void controlTextIsVisibleWithoutLosingUnicode() {
        assertEquals("\"A\\u0000\\u000a😀漢字\"", ResultPresentation.escaped("A\0\n😀漢字"));
    }

    /**
     * Creates a Java-only execution snapshot for presentation controls.
     *
     * @return single-participant execution facts
     */
    private static ExecutionInfo execution() {
        return ExecutionInfo.builder(1, 1).poolHelpers(0).participantsUsed(1).peakParticipants(1).build();
    }

    /**
     * Renders a single caller-built barcode without invoking native recognition.
     *
     * @param barcode independent barcode snapshot
     * @return rendered text and fitted polygons
     */
    private static ResultPresentation present(final Barcode barcode) {
        final DecodingResult result = DecodingResult.builder(true, Optional.of(LocalizationStop.COMPLETE),
            execution()).barcodes(Collections.singletonList(barcode)).build();
        return new ResultPresentation(AnalysisWorker.Outcome.decoding(result, 0));
    }
}
