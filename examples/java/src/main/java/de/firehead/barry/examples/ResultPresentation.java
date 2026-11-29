// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.examples;

import de.firehead.barry.output.AztecDetails;
import de.firehead.barry.output.Barcode;
import de.firehead.barry.output.BarcodeDetails;
import de.firehead.barry.output.DataBarDetails;
import de.firehead.barry.output.DataMatrixDetails;
import de.firehead.barry.output.DecodingResult;
import de.firehead.barry.output.DotCodeDetails;
import de.firehead.barry.output.EanUpcDetails;
import de.firehead.barry.output.ExactPayloadDetails;
import de.firehead.barry.output.ExecutionInfo;
import de.firehead.barry.output.ItfDetails;
import de.firehead.barry.output.LinearDetails;
import de.firehead.barry.output.MaxiCodeDetails;
import de.firehead.barry.output.Pdf417Details;
import de.firehead.barry.output.QRDetails;
import java.util.Arrays;
import java.util.List;
import java.util.Optional;

/** Complete typed presentation; counted binary data is never replaced with guessed text. */
final class ResultPresentation {
    private static final byte[] NO_APPEND_ID = new byte[0];

    private ResultPresentation() { }

    /**
     * Renders all records and execution facts, marking unavailable metadata distinctly.
     * @param width normalized scanned width in pixels
     * @param height normalized scanned height in pixels
     * @param result independent full-scan result, complete or partial
     * @return human-readable result with escaped text and exact unsigned payload bytes
     */
    static String format(final int width, final int height, final DecodingResult result) {
        final StringBuilder out = new StringBuilder();
        final List<Barcode> barcodes = result.getBarcodes();
        out.append("Dimensions: ").append(width).append('x').append(height).append('\n')
            .append("Barcodes: ").append(barcodes.size()).append('\n');
        int index = 0;
        for (final Barcode barcode : barcodes) {
            final BarcodeDetails details = barcode.getDetails();
            final double[] corners = barcode.getCorners();
            final Optional<String> text = barcode.getText();
            out.append("\n#").append(++index).append(' ')
                .append(details instanceof DataBarDetails ? "GS1 DataBar"
                    : details instanceof MaxiCodeDetails ? "MaxiCode"
                    : details instanceof DotCodeDetails ? "DotCode"
                    : details instanceof EanUpcDetails ? "EAN/UPC"
                    : details instanceof ItfDetails ? "ITF / " + ((ItfDetails) details).getSubtype()
                    : barcode.getSymbology().name())
                .append("\nText available: ").append(text.isPresent()).append("\nText (escaped): ")
                .append(text.map(value -> escaped(details instanceof DataBarDetails
                    || details instanceof DotCodeDetails
                    ? value.replace("\u001d", "<GS>") : value)).orElse("<unavailable>"))
                .append("\nBounds: ").append(barcode.getLeft()).append(',').append(barcode.getTop())
                .append(" .. ").append(barcode.getRight()).append(',').append(barcode.getBottom())
                .append(" (right/bottom exclusive)\nCorners: ").append(Arrays.toString(corners))
                .append("\nFit error: ").append(barcode.getFitError()).append('\n');
            if (details instanceof ExactPayloadDetails) {
                out.append("Payload ");
                hexadecimal(out, ((ExactPayloadDetails) details).getPayloadBytes());
            }
            if (details instanceof LinearDetails) {
                final LinearDetails linear = (LinearDetails) details;
                out.append("Linear votes: ").append(linear.getVotes()).append("; scanlines: ")
                    .append(linear.getScanlines()).append('\n');
            } else if (details instanceof EanUpcDetails) {
                final EanUpcDetails retail = (EanUpcDetails) details;
                out.append("Subtype: ").append(retail.getSubtype())
                    .append("; supplement: ").append(retail.getSupplement().orElse("<absent>"))
                    .append("\nPrimary votes: ").append(retail.getVotes()).append("; scanlines: ")
                    .append(retail.getScanlines()).append('\n');
            } else if (details instanceof ItfDetails) {
                final ItfDetails itf = (ItfDetails) details;
                out.append("Linear votes: ").append(itf.getVotes()).append("; scanlines: ")
                    .append(itf.getScanlines()).append('\n');
            } else if (details instanceof QRDetails) {
                final QRDetails qr = (QRDetails) details;
                out.append("QR subtype: ").append(qr.getSubtype()).append('\n');
                out.append("QR version: ").append(qr.getVersion()).append("; error correction: ")
                    .append(qr.getErrorCorrection()).append("; mask: ").append(qr.getMask())
                    .append("; corrected codewords: ").append(qr.getCorrectedCodewords())
                    .append("\nFNC1: ").append(qr.getFnc1().orElse(0)).append("; application indicator: ")
                    .append(qr.getApplicationIndicator().orElse(-1)).append("; append index/count/parity: ")
                    .append(qr.getSequenceIndex().orElse(-1)).append('/').append(qr.getSequenceCount().orElse(0))
                    .append('/').append(qr.getSequenceParity().orElse(-1)).append('\n')
                    .append("Original QR segment bytes: not exposed by the public API\n");
            } else if (details instanceof DataMatrixDetails) {
                final DataMatrixDetails dm = (DataMatrixDetails) details;
                out.append("Data Matrix rows/columns: ").append(dm.getRows()).append('/')
                    .append(dm.getColumns()).append("; ECI: ").append(dm.getEci().orElse(-1))
                    .append("; GS1: ").append(dm.isGs1()).append("; corrected codewords: ")
                    .append(dm.getCorrectedCodewords()).append("\nMacro: ").append(dm.getMacro().orElse(0))
                    .append("; append index/count/file ID: ").append(dm.getSequenceIndex().orElse(-1))
                    .append('/').append(dm.getSequenceCount().orElse(0)).append('/')
                    .append(dm.getSequenceFileId().orElse(-1)).append("; reader programming: ")
                    .append(dm.isReaderProgramming()).append("; FNC1 position: ")
                    .append(dm.getFnc1Position().orElse(0)).append("; application indicator: ")
                    .append(dm.getApplicationIndicator().orElse(-1)).append('\n');
            } else if (details instanceof Pdf417Details) {
                pdf(out, (Pdf417Details) details);
            } else if (details instanceof AztecDetails) {
                final AztecDetails aztec = (AztecDetails) details;
                out.append("Aztec variant: ").append(aztec.isCompact() ? "Compact" : "Full-Range")
                    .append("; layers: ").append(aztec.getLayers()).append("; data codewords: ")
                    .append(aztec.getDataCodewords()).append("; corrected payload/mode codewords: ")
                    .append(aztec.getCorrectedCodewords()).append('/')
                    .append(aztec.getModeCorrectedCodewords()).append('\n');
                for (final AztecDetails.EciControl control : aztec.getEciControls()) {
                    out.append("ECI byte offset/assignment: ").append(control.getOffset())
                        .append('/').append(control.getAssignment()).append('\n');
                }
                out.append("GS1: ").append(aztec.isGs1()).append("; reader initialization: ")
                    .append(aztec.isReaderInitialization()).append("; append index/count: ")
                    .append(aztec.getSequenceIndex().orElse(-1)).append('/').append(aztec.getSequenceCount().orElse(0))
                    .append("\nAppend identifier ");
                hexadecimal(out, aztec.getSequenceIdBytes().orElse(NO_APPEND_ID));
            } else if (details instanceof MaxiCodeDetails) {
                final MaxiCodeDetails m = (MaxiCodeDetails) details;
                out.append("MaxiCode mode: ").append(m.getMode());
                if (m.getMode() == 6) out.append(" (scanner-programming data)");
                out.append('\n');
                final Optional<String> postalCode = m.getPostalCode();
                if (postalCode.isPresent()) {
                    out.append("Postal code: ").append(escaped(postalCode.get()))
                        .append("; country code: ").append(m.getCountryCode().get())
                        .append("; service class: ").append(m.getServiceClass().get()).append('\n');
                }
                out.append("Corrected primary/secondary codewords: ")
                    .append(m.getPrimaryCorrectedCodewords()).append('/')
                    .append(m.getSecondaryCorrectedCodewords())
                    .append("; append index/count: ").append(m.getSequenceIndex().orElse(-1))
                    .append('/').append(m.getSequenceCount().orElse(0)).append('\n');
                for (final MaxiCodeDetails.EciControl e : m.getEciControls()) {
                    out.append("ECI byte offset/assignment: ").append(e.getOffset())
                        .append('/').append(e.getAssignment()).append('\n');
                }
            } else if (details instanceof DataBarDetails) {
                final DataBarDetails dataBar = (DataBarDetails) details;
                final DataBarDetails.Linkage linkage = dataBar.getLinkage();
                out.append("DataBar layout: ").append(dataBar.getLayout())
                    .append("; primary rows: ").append(dataBar.getDataRows()).append('\n');
                if (linkage == DataBarDetails.Linkage.LINKED_UNREAD) {
                    out.append("Linked component unread — primary only\n");
                } else {
                    out.append("Linkage: ").append(linkage.name().replace('_', '-')).append('\n');
                }
                for (final DataBarDetails.Packet packet : dataBar.getExtraPackets()) {
                    out.append(packet.getIdentifier()).append(' ');
                    hexadecimal(out, packet.getBytes());
                }
            } else if (details instanceof DotCodeDetails) {
                final DotCodeDetails dotcode = (DotCodeDetails) details;
                out.append("DotCode rows/columns: ").append(dotcode.getRows()).append('/')
                    .append(dotcode.getColumns()).append("; mask: ").append(dotcode.getMask())
                    .append("; corrected codewords: ").append(dotcode.getCorrectedCodewords())
                    .append("\nGS1: ").append(dotcode.isGs1()).append("; reader programming: ")
                    .append(dotcode.isReaderProgramming())
                    .append("\nMacro: ").append(dotcode.getMacroFormat().orElse("<absent>")).append('\n');
                if (dotcode.getSequenceCount().isPresent()) {
                    out.append("Append index/count: ").append(dotcode.getSequenceIndex().getAsInt())
                        .append('/').append(dotcode.getSequenceCount().getAsInt()).append('\n');
                }
                for (final AztecDetails.EciControl e : dotcode.getEciControls()) {
                    out.append("ECI byte offset/assignment: ").append(e.getOffset())
                        .append('/').append(e.getAssignment()).append('\n');
                }
            }
        }
        final ExecutionInfo execution = result.getExecution();
        out.append("\nComplete: ").append(result.isComplete()).append("; stop: ")
            .append(result.getStopReason().map(Enum::name).orElse("<absent>")).append('\n');
        if (barcodes.isEmpty()) {
            out.append(result.isComplete() ? "Completed with no decoded records.\n"
                    : "Stopped before completion with no decoded records.\n");
        }
        out.append("Elapsed ms: ").append(result.getElapsedMs())
            .append("; localization ms: ").append(result.getLocalizationMs()).append('\n')
            .append("Execution available CPUs: ").append(execution.getAvailableCpus())
            .append("; participant limit: ").append(execution.getParticipantLimit())
            .append("; pool helpers: ").append(execution.getPoolHelpers())
            .append("; participants used: ").append(execution.getParticipantsUsed())
            .append("; peak participants: ").append(execution.getPeakParticipants()).append('\n');
        return out.toString();
    }

    /**
     * Prints every PDF-family header, ECI control and optional Macro field.
     * @param out text accumulator
     * @param pdf immutable Full, Compact or Micro details
     */
    private static void pdf(final StringBuilder out, final Pdf417Details pdf) {
        final Pdf417Details.EciControl[] controls = pdf.getEciControls();
        final Optional<Pdf417Details.MacroDetails> macroDetails = pdf.getMacroDetails();
        out.append("PDF subtype: ").append(pdf.getSubtype()).append('\n');
        out.append("PDF variant: ").append(pdf.getVariant()).append("; rows/columns: ")
            .append(pdf.getRows()).append('/').append(pdf.getColumns())
            .append("; error correction level/parity/corrected: ")
            .append(pdf.getErrorCorrectionLevel().orElse(-1)).append('/')
            .append(pdf.getErrorCorrectionCodewords()).append('/').append(pdf.getCorrectedCodewords())
            .append("; ECI: ").append(pdf.getEci().orElse(-1)).append("; reader initialization: ")
            .append(pdf.isReaderInitialization()).append("\nECI controls: ")
            .append(controls.length).append('\n');
        for (final Pdf417Details.EciControl control : controls) {
            out.append("  Byte offset/control/assignment: ").append(control.getOffset()).append('/')
                .append(control.getControl()).append('/').append(control.getAssignment()).append('\n');
        }
        if (!macroDetails.isPresent()) {
            out.append("Macro: <absent>\n");
        } else {
            final Pdf417Details.MacroDetails macro = macroDetails.get();
            final int[] optionalFields = macro.getOptionalFields();
            out.append("Macro segment index: ").append(macro.getSegmentIndex())
                .append("; file ID: ").append(escaped(macro.getFileId()))
                .append("; last segment: ").append(macro.isLastSegment())
                .append("\nMacro raw optional codewords: ").append(Arrays.toString(optionalFields))
                .append('\n');
        }
    }

    /**
     * Prints counted binary data without interpreting it as text.
     * @param out text accumulator
     * @param bytes exact independent byte snapshot
     */
    private static void hexadecimal(final StringBuilder out, final byte[] bytes) {
        out.append("hex (").append(bytes.length).append(" bytes): ");
        for (final byte value : bytes) {
            out.append("0123456789ABCDEF".charAt((value & 255) >>> 4))
                .append("0123456789ABCDEF".charAt(value & 15));
        }
        out.append('\n');
    }

    /**
     * Quotes text without allowing control characters to corrupt the result layout.
     * @param text available Unicode text, possibly empty
     * @return quoted text with controls and surrogate code units escaped
     */
    private static String escaped(final String text) {
        final StringBuilder out = new StringBuilder("\"");
        for (int i = 0; i < text.length(); i++) {
            final char c = text.charAt(i);
            if (c == '"' || c == '\\') {
                out.append('\\').append(c);
            } else if (Character.isISOControl(c) || Character.isSurrogate(c)
                    || c == '\u2028' || c == '\u2029') {
                out.append("\\u");
                for (int shift = 12; shift >= 0; shift -= 4) {
                    out.append("0123456789abcdef".charAt((c >>> shift) & 15));
                }
            } else {
                out.append(c);
            }
        }
        return out.append('"').toString();
    }
}
