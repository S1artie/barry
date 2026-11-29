// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
package de.firehead.barry.example;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import de.firehead.barry.output.Barcode;
import de.firehead.barry.output.DataBarDetails;
import de.firehead.barry.output.DataMatrixDetails;
import de.firehead.barry.output.DecodingResult;
import de.firehead.barry.output.ExecutionInfo;
import de.firehead.barry.output.LocalizationStop;
import de.firehead.barry.output.QRDetails;
import de.firehead.barry.symbologies.QrSubtype;
import de.firehead.barry.symbologies.Symbology;
import java.util.Arrays;
import org.junit.Test;

/** Presenter cases use independent public values, not simulated scanner calls. */
public final class ResultPresentationTest {
    private static final double[] CORNERS = {1, 1, 6, 1, 6, 5, 1, 5};

    private static String render(final LocalizationStop stop, final Barcode... records) {
        final DecodingResult result = DecodingResult.builder(stop == LocalizationStop.COMPLETE, stop,
                ExecutionInfo.builder(1, 1).build()).barcodes(Arrays.asList(records)).build();
        return ResultPresentation.render(result, 32, 32);
    }

    @Test public void distinguishesEmptyOutcomesAndRetainsReadsPastDeadline() {
        final Barcode binary = Barcode.builder(Symbology.DATA_MATRIX,
                DataMatrixDetails.builder(new byte[] {0, (byte) 255}, 26, 26).build()).corners(CORNERS).build();
        for (final LocalizationStop stop : Arrays.asList(LocalizationStop.COMPLETE, LocalizationStop.DEADLINE)) {
            final String empty = render(stop);
            assertTrue(empty.contains("Barcodes: 0"));
            assertTrue(empty.contains(stop == LocalizationStop.COMPLETE ? "Configured passes completed without a read."
                    : "Search stopped without a committed read."));
            final String nonempty = render(stop, binary);
            assertTrue(nonempty.contains("Barcodes: 1"));
            assertTrue(nonempty.contains("Stop reason: " + stop.name()));
            assertTrue(nonempty.contains("Complete: " + (stop == LocalizationStop.COMPLETE)));
            assertTrue(nonempty.contains("Text (escaped): (unavailable)"));
            assertTrue(nonempty.contains("Exact payload bytes (2): [0, 255]"));
        }
    }

    @Test public void keepsEmptyPayloadQrTextAndSeparateDataBarPackets() {
        final Barcode empty = Barcode.builder(Symbology.DATA_MATRIX,
                DataMatrixDetails.builder(new byte[0], 26, 26).textAvailable(true).build())
                .text("").corners(CORNERS).build();
        final String available = render(LocalizationStop.COMPLETE, empty);
        assertTrue(available.contains("Text (escaped): \"\""));
        assertTrue(available.contains("Exact payload bytes (0): []"));

        final Barcode qr = Barcode.builder(Symbology.QR_CODE, QRDetails.builder(QrSubtype.MODEL_2, 1, "L", 0).build())
                .text("é").corners(CORNERS).build();
        final String qrText = render(LocalizationStop.COMPLETE, qr);
        assertTrue(qrText.contains("Text (escaped): \"é\""));
        assertFalse(qrText.contains("Exact payload bytes"));

        final DataBarDetails details = DataBarDetails.builder(DataBarDetails.Layout.EXPANDED, 1,
                DataBarDetails.Linkage.CC_B, 5).secondaryOffset(6).extraPackets(Arrays.asList(
                        DataBarDetails.Packet.builder("]e1", new byte[] {'2', '1', 'X'}).build(),
                        DataBarDetails.Packet.builder("]e2", new byte[] {0, (byte) 255}).build())).build();
        final String ordinary = "10ABC\u001d21X";
        final Barcode dataBar = Barcode.builder(Symbology.GS1_DATABAR, details).text(ordinary).corners(CORNERS).build();
        final String shown = render(LocalizationStop.COMPLETE, dataBar);
        assertTrue(shown.contains("10ABC<GS>21X"));
        assertTrue(shown.contains("Extra packet ]e1 hex (3 bytes): 323158"));
        assertTrue(shown.contains("Extra packet ]e2 hex (2 bytes): 00FF"));
        assertFalse(shown.contains("Exact payload bytes"));
        assertEquals(ordinary, dataBar.getText().get());
    }
}
