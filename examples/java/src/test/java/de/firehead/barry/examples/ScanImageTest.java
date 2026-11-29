// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.examples;

import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.input.symbologies.DataBarOptions;
import de.firehead.barry.input.symbologies.EanUpcOptions;
import de.firehead.barry.input.symbologies.Pdf417Options;
import de.firehead.barry.input.symbologies.SymbologyOptions;
import de.firehead.barry.output.Barcode;
import de.firehead.barry.output.DataMatrixDetails;
import de.firehead.barry.output.DecodingResult;
import de.firehead.barry.output.ExecutionInfo;
import de.firehead.barry.output.LocalizationStop;
import de.firehead.barry.symbologies.DataBarSubtype;
import de.firehead.barry.symbologies.Pdf417Subtype;
import de.firehead.barry.symbologies.Symbology;
import java.util.Collections;
import java.util.EnumSet;
import java.util.Optional;
import java.util.Set;
import org.junit.Test;
import static org.junit.Assert.*;

/** CLI selection and presentation controls; these caller-built values are not inference results. */
public final class ScanImageTest {
    @Test public void explicitAllSnapshotsDiscoveredFamiliesAndRetailOverride() {
        final EnumSet<Symbology> discovered = EnumSet.of(Symbology.CODE_39, Symbology.EAN_UPC);
        final EanUpcOptions retail = (EanUpcOptions) ScanImage.familyOptions(Symbology.EAN_UPC,
                new String[]{"image", "ALL", "NONE", "REQUIRE_2"});
        final ScanOptions submitted = ScanImage.allOptions(discovered, Optional.of(retail));
        discovered.clear();
        final Set<SymbologyOptions> enabled = submitted.getSymbologies().get().getSymbologies();
        final EnumSet<Symbology> families = EnumSet.noneOf(Symbology.class);
        for (final SymbologyOptions value : enabled) {
            families.add(value.getSymbology());
            if (value.getSymbology() == Symbology.EAN_UPC) {
                final EanUpcOptions actual = (EanUpcOptions) value;
                assertEquals(EanUpcOptions.SupplementPolicy.REQUIRE_2, actual.getSupplement());
                assertTrue(actual.getSubtypes().get().getSubtypes().isEmpty());
            }
        }
        assertEquals(EnumSet.of(Symbology.CODE_39, Symbology.EAN_UPC), families);
        assertTrue(ScanImage.allOptions(discovered, Optional.of(retail)).getSymbologies().get().getSymbologies().isEmpty());
        assertFalse(ScanOptions.defaults().getSymbologies().isPresent());
        final Pdf417Options pdf = (Pdf417Options) ScanImage.familyOptions(Symbology.PDF417,
                new String[]{"image", "PDF417", "MICROPDF417"});
        assertEquals(EnumSet.of(Pdf417Subtype.MICROPDF417), pdf.getSubtypes().get().getSubtypes());
    }

    @Test public void dataBarLinkageAcceptsOnlyExactBooleanTokens() {
        final Symbology family = Symbology.GS1_DATABAR;
        final String name = family.name();
        final DataBarOptions omitted = (DataBarOptions) ScanImage.familyOptions(family,
                new String[] {"image", name});
        final DataBarOptions selected = (DataBarOptions) ScanImage.familyOptions(family,
                new String[] {"image", name, "LIMITED"});
        final DataBarOptions enabled = (DataBarOptions) ScanImage.familyOptions(family,
                new String[] {"image", name, "NONE", "true"});
        final DataBarOptions primaryOnly = (DataBarOptions) ScanImage.familyOptions(family,
                new String[] {"image", name, "ALL", "false"});
        assertTrue(omitted.isReadLinkedComponent());
        assertTrue(selected.isReadLinkedComponent());
        assertEquals(EnumSet.of(DataBarSubtype.LIMITED), selected.getSubtypes().get().getSubtypes());
        assertTrue(enabled.isReadLinkedComponent());
        assertTrue(enabled.getSubtypes().get().getSubtypes().isEmpty());
        assertFalse(primaryOnly.isReadLinkedComponent());
        assertEquals(EnumSet.allOf(DataBarSubtype.class), primaryOnly.getSubtypes().get().getSubtypes());
        for (final String invalid : new String[] {"False", "TRUE", "1", "", " false"}) {
            assertThrows(IllegalArgumentException.class, () -> ScanImage.familyOptions(family,
                    new String[] {"image", name, "ALL", invalid}));
        }
        assertThrows(IllegalArgumentException.class, () -> ScanImage.familyOptions(family,
                new String[] {"image", name, "ALL", "false", "extra"}));
    }

    @Test public void completionIsSeparateFromCommittedRecordsAndExactBytes() {
        final ExecutionInfo execution = ExecutionInfo.builder(1, 1).poolHelpers(0)
                .participantsUsed(1).peakParticipants(1).build();
        final Barcode binary = Barcode.builder(Symbology.DATA_MATRIX,
                DataMatrixDetails.builder(new byte[]{0, (byte) 255}, 10, 10).build())
                .corners(new double[]{0,0,10,0,10,10,0,10}).build();
        final DecodingResult partial = DecodingResult.builder(false, LocalizationStop.DEADLINE, execution)
                .barcodes(Collections.singletonList(binary)).build();
        final String shown = ResultPresentation.format(10, 10, partial);
        assertTrue(shown.contains("Text available: false"));
        assertTrue(shown.contains("Text (escaped): <unavailable>"));
        assertTrue(shown.contains("Payload hex (2 bytes): 00FF"));
        assertTrue(shown.indexOf("Payload hex") < shown.indexOf("Complete: false; stop: DEADLINE"));
        for (final LocalizationStop reason : new LocalizationStop[]{LocalizationStop.COMPLETE, LocalizationStop.DEADLINE}) {
            final boolean complete = reason == LocalizationStop.COMPLETE;
            final DecodingResult empty = DecodingResult.builder(complete, reason, execution).build();
            final String message = ResultPresentation.format(10, 10, empty);
            assertTrue(message.contains("Barcodes: 0"));
            assertTrue(message.contains(complete ? "Completed with no decoded records."
                    : "Stopped before completion with no decoded records."));
        }
    }
}
