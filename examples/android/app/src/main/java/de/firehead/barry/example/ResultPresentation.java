// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
package de.firehead.barry.example;

import de.firehead.barry.symbologies.DataBarSubtype;
import de.firehead.barry.symbologies.ItfSubtype;
import de.firehead.barry.symbologies.Pdf417Subtype;
import de.firehead.barry.symbologies.QrSubtype;
import de.firehead.barry.symbologies.Symbology;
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
import java.util.Locale;
import java.util.Optional;

/** Complete typed presentation extracted from the public GUI, without GUI/protocol dependencies. */
final class ResultPresentation {
    private static final byte[] NO_APPEND_ID = new byte[0];

    private ResultPresentation() { }

    static String itfLabel(final ItfSubtype subtype) {
        switch (subtype) {
            case STANDARD: return "Standard ITF";
            case IATA_2_OF_5: return "IATA 2 of 5";
            case ITF_14: return "ITF-14";
            default: throw new AssertionError(subtype);
        }
    }

    static String qrLabel(final QrSubtype subtype) {
        switch (subtype) {
            case MODEL_1: return "Model 1";
            case MODEL_2: return "Model 2";
            case MICRO_QR: return "Micro QR";
            default: throw new AssertionError(subtype);
        }
    }

    static String pdfLabel(final Pdf417Subtype subtype) {
        return subtype == Pdf417Subtype.STANDARD ? "Standard PDF417 (Full and Compact)" : "MicroPDF417";
    }

    static String dataBarLabel(final DataBarSubtype subtype) {
        switch (subtype) {
            case OMNIDIRECTIONAL: return "Omnidirectional";
            case TRUNCATED: return "Truncated";
            case STACKED: return "Stacked";
            case STACKED_OMNIDIRECTIONAL: return "Stacked Omnidirectional";
            case LIMITED: return "Limited";
            case EXPANDED: return "Expanded";
            case EXPANDED_STACKED: return "Expanded Stacked";
            default: throw new AssertionError(subtype);
        }
    }

    static String render(final DecodingResult result, final int width, final int height) {
        final StringBuilder out = new StringBuilder();
        final List<Barcode> barcodes = result.getBarcodes();
        out.append("Normalized dimensions: ").append(width).append('x').append(height)
            .append("\nElapsed ms: ").append(result.getElapsedMs())
            .append("\nLocalization ms: ").append(result.getLocalizationMs()).append('\n');
        final ExecutionInfo execution = result.getExecution();
        out.append("Available CPUs: ").append(execution.getAvailableCpus())
            .append("\nParticipant limit: ").append(execution.getParticipantLimit())
            .append("\nPool helpers: ").append(execution.getPoolHelpers())
            .append("\nParticipants used: ").append(execution.getParticipantsUsed())
            .append("\nPeak participants: ").append(execution.getPeakParticipants())
            .append("\nBarcodes: ").append(barcodes.size()).append('\n');
        int index = 0;
        for (final Barcode b : barcodes) {
            final BarcodeDetails details = b.getDetails();
            final double[] corners = b.getCorners();
            final Optional<String> text = b.getText();
            out.append("\n#").append(++index).append(' ')
                .append(details instanceof MaxiCodeDetails ? "MaxiCode"
                        : details instanceof DataBarDetails ? "GS1 DataBar"
                        : details instanceof DotCodeDetails ? "DotCode"
                        : b.getSymbology() == Symbology.EAN_UPC ? "EAN/UPC" : b.getSymbology().name())
                .append("\nText available: ").append(text.isPresent())
                .append("\nText (escaped): ")
                .append(text.map((final String value) -> details instanceof DataBarDetails
                        ? value.replace("\u001d", "<GS>")
                        : escaped(value, details instanceof DotCodeDetails && ((DotCodeDetails) details).isGs1()))
                        .orElse("(unavailable)"))
                .append("\nBounds: ").append(b.getLeft()).append(',').append(b.getTop())
                .append(" .. ").append(b.getRight()).append(',').append(b.getBottom())
                .append(" (exclusive)\nFitted corners: ").append(Arrays.toString(corners))
                .append("\nFit error: ").append(b.getFitError()).append('\n');
            if (details instanceof ExactPayloadDetails) {
                binary(out, ((ExactPayloadDetails) details).getPayloadBytes());
            }
            if (details instanceof EanUpcDetails) {
                final EanUpcDetails retail = (EanUpcDetails) details;
                out.append("Retail subtype: ").append(retail.getSubtype().name().replace('_', '-'))
                    .append("\nSupplement: ").append(retail.getSupplement().orElse("(absent)"))
                    .append("\nVotes: ").append(retail.getVotes())
                    .append("; scanlines: ").append(retail.getScanlines()).append('\n');
            } else if (details instanceof ItfDetails) {
                final ItfDetails itf = (ItfDetails) details;
                out.append("ITF subtype: ").append(itfLabel(itf.getSubtype()))
                    .append("\nVotes: ").append(itf.getVotes())
                    .append("; scanlines: ").append(itf.getScanlines()).append('\n');
            } else if (details instanceof LinearDetails) {
                final LinearDetails linear = (LinearDetails) details;
                out.append("Votes: ").append(linear.getVotes())
                    .append("; scanlines: ").append(linear.getScanlines()).append('\n');
            } else if (details instanceof DataBarDetails) {
                final DataBarDetails d = (DataBarDetails) details;
                final DataBarDetails.Layout layout = d.getLayout();
                out.append("Layout: ").append(layout == DataBarDetails.Layout.OMNIDIRECTIONAL_OR_TRUNCATED
                        ? "Omnidirectional or Truncated" : layout == DataBarDetails.Layout.STACKED_UNSPECIFIED
                        ? "Stacked layout unspecified" : layout.toString().replace('_', ' ')).append("\nLinkage: ");
                switch (d.getLinkage()) {
                    case LINKED_UNREAD: out.append("Linked component unread — primary only"); break;
                    case CC_A: out.append("CC-A"); break;
                    case CC_B: out.append("CC-B"); break;
                    default: out.append("Standalone");
                }
                out.append("\nPrimary rows: ").append(d.getDataRows())
                    .append("; primary bytes: ").append(d.getPrimaryLength())
                    .append("; secondary byte offset: ")
                    .append(d.getSecondaryOffset().isPresent()
                        ? Integer.toString(d.getSecondaryOffset().getAsInt()) : "(absent)")
                    .append("\nVotes: ").append(d.getVotes())
                    .append("; scanlines: ").append(d.getScanlines()).append('\n');
                for (final DataBarDetails.Packet packet : d.getExtraPackets()) {
                    out.append("Extra packet ").append(packet.getIdentifier()).append(' ');
                    hexadecimal(out, packet.getBytes());
                }
            } else if (details instanceof QRDetails) {
                final QRDetails q = (QRDetails) details;
                out.append("QR subtype: ").append(qrLabel(q.getSubtype()))
                    .append("\nQR version: ").append(q.getVersion()).append("; EC: ")
                    .append(q.getErrorCorrection()).append("; mask: ").append(q.getMask())
                    .append("; corrected codewords: ").append(q.getCorrectedCodewords())
                    .append("\nFNC1: ").append(q.getFnc1().orElse(0)).append("; application indicator: ")
                    .append(q.getApplicationIndicator().orElse(-1)).append("; sequence index/count/parity: ")
                    .append(q.getSequenceIndex().orElse(-1)).append('/').append(q.getSequenceCount().orElse(0))
                    .append('/').append(q.getSequenceParity().orElse(-1)).append('\n')
                    .append("Original QR segment bytes: not exposed by this API (text is not bytes).\n");
            } else if (details instanceof DataMatrixDetails) {
                final DataMatrixDetails d = (DataMatrixDetails) details;
                out.append("Data Matrix rows/columns: ").append(d.getRows()).append('/')
                    .append(d.getColumns()).append("; ECI: ").append(d.getEci().orElse(-1))
                    .append("; GS1: ").append(d.isGs1()).append("; corrected codewords: ")
                    .append(d.getCorrectedCodewords()).append("\nMacro: ").append(d.getMacro().orElse(0))
                    .append("; sequence index/count/file: ").append(d.getSequenceIndex().orElse(-1))
                    .append('/').append(d.getSequenceCount().orElse(0)).append('/')
                    .append(d.getSequenceFileId().orElse(-1)).append("; reader programming: ")
                    .append(d.isReaderProgramming()).append("; FNC1 position: ")
                    .append(d.getFnc1Position().orElse(0)).append("; application indicator: ")
                    .append(d.getApplicationIndicator().orElse(-1)).append('\n');
            } else if (details instanceof Pdf417Details) {
                final Pdf417Details p = (Pdf417Details) details;
                final Pdf417Details.EciControl[] controls = p.getEciControls();
                out.append("PDF417 subtype: ").append(pdfLabel(p.getSubtype()))
                    .append("\nPDF variant: ").append(p.getVariant()).append("; rows/columns: ")
                    .append(p.getRows()).append('/').append(p.getColumns())
                    .append("; EC level/parity/corrected: ").append(p.getErrorCorrectionLevel().orElse(-1))
                    .append('/').append(p.getErrorCorrectionCodewords()).append('/')
                    .append(p.getCorrectedCodewords()).append("; ECI: ").append(p.getEci().orElse(-1))
                    .append("; reader initialization: ").append(p.isReaderInitialization())
                    .append("\nECI controls: ").append(controls.length).append('\n');
                for (final Pdf417Details.EciControl e : controls) {
                    out.append("ECI byte offset/control/assignment: ").append(e.getOffset())
                        .append('/').append(e.getControl()).append('/')
                        .append(e.getAssignment()).append('\n');
                }
                final Optional<Pdf417Details.MacroDetails> macroDetails = p.getMacroDetails();
                if (!macroDetails.isPresent()) out.append("Macro: (absent)\n");
                else {
                    final Pdf417Details.MacroDetails macro = macroDetails.get();
                    final int[] optional = macro.getOptionalFields();
                    out.append("Macro segment/file/last: ").append(macro.getSegmentIndex())
                        .append('/').append(escaped(macro.getFileId())).append('/')
                        .append(macro.isLastSegment()).append("; raw optional words: ")
                        .append(Arrays.toString(optional)).append('\n');
                }
            } else if (details instanceof AztecDetails) {
                final AztecDetails a = (AztecDetails) details;
                out.append("Aztec variant: ").append(a.isCompact() ? "Compact" : "Full-Range")
                    .append("; layers: ").append(a.getLayers()).append("; data codewords: ")
                    .append(a.getDataCodewords()).append("; corrected payload/mode codewords: ")
                    .append(a.getCorrectedCodewords()).append('/')
                    .append(a.getModeCorrectedCodewords()).append('\n');
                for (final AztecDetails.EciControl e : a.getEciControls()) {
                    out.append("ECI byte offset/assignment: ").append(e.getOffset())
                        .append('/').append(e.getAssignment()).append('\n');
                }
                out.append("GS1: ").append(a.isGs1()).append("; reader initialization: ")
                    .append(a.isReaderInitialization()).append("; append index/count: ")
                    .append(a.getSequenceIndex().orElse(-1)).append('/').append(a.getSequenceCount().orElse(0))
                    .append("\nAppend identifier ");
                hexadecimal(out, a.getSequenceIdBytes().orElse(NO_APPEND_ID));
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
            } else if (details instanceof DotCodeDetails) {
                final DotCodeDetails dot = (DotCodeDetails) details;
                out.append("Rows/columns: ").append(dot.getRows()).append('/').append(dot.getColumns())
                    .append("; mask: ").append(dot.getMask())
                    .append("; corrected codewords: ").append(dot.getCorrectedCodewords())
                    .append("\nGS1: ").append(dot.isGs1())
                    .append("; reader programming: ").append(dot.isReaderProgramming() ? "Scanner programming data" : "No")
                    .append("; macro format: ").append(dot.getMacroFormat().orElse("(absent)")).append('\n');
                if (dot.getSequenceIndex().isPresent()) {
                    out.append("Append index/count (one-based): ").append(dot.getSequenceIndex().getAsInt())
                        .append('/').append(dot.getSequenceCount().getAsInt()).append('\n');
                }
                for (final AztecDetails.EciControl e : dot.getEciControls()) {
                    out.append("ECI byte offset/assignment: ").append(e.getOffset())
                        .append('/').append(e.getAssignment()).append('\n');
                }
            }
        }
        out.append("\nComplete: ").append(result.isComplete())
            .append("\nStop reason: ").append(result.getStopReason().map(Enum::name).orElse("(absent)"))
            .append('\n');
        if (barcodes.isEmpty()) {
            out.append(result.isComplete() ? "Configured passes completed without a read."
                    : "Search stopped without a committed read.").append('\n');
        }
        return out.toString();
    }

    private static void binary(final StringBuilder out, final byte[] payload) {
        out.append("Exact payload bytes (").append(payload.length).append("): [");
        for (int i = 0; i < payload.length; i++) {
            if (i != 0) out.append(", ");
            out.append(payload[i] & 255);
        }
        out.append("]\n");
    }

    private static void hexadecimal(final StringBuilder out, final byte[] bytes) {
        out.append("hex (").append(bytes.length).append(" bytes): ");
        for (final byte value : bytes) {
            out.append("0123456789ABCDEF".charAt((value & 255) >>> 4))
                .append("0123456789ABCDEF".charAt(value & 15));
        }
        out.append('\n');
    }

    private static String escaped(final String text) {
        return escaped(text, false);
    }

    private static String escaped(final String text, final boolean visibleGs) {
        final StringBuilder out = new StringBuilder("\"");
        for (int i = 0; i < text.length(); i++) {
            final char c = text.charAt(i);
            if (visibleGs && c == 0x1d) out.append("<GS>");
            else if (c == '"' || c == '\\') out.append('\\').append(c);
            else if (Character.isISOControl(c) || Character.isSurrogate(c)) {
                out.append(String.format(Locale.ROOT, "\\u%04x", (int) c));
            } else out.append(c);
        }
        return out.append('"').toString();
    }
}
