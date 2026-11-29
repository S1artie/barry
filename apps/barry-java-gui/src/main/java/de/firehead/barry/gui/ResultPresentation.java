// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.gui;

import de.firehead.barry.symbologies.ItfSubtype;
import de.firehead.barry.Region;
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
import de.firehead.barry.output.HanXinDetails;
import de.firehead.barry.output.ItfDetails;
import de.firehead.barry.output.LinearDetails;
import de.firehead.barry.output.MaxiCodeDetails;
import de.firehead.barry.output.LocalizationResult;
import de.firehead.barry.output.Pdf417Details;
import de.firehead.barry.output.QRDetails;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;
import java.util.Optional;

/**
 * Renders independent snapshots without conflating localization with decoding.
 *
 * <p>Binary payloads remain counted unsigned bytes; unavailable text never acquires a guessed
 * character encoding. Linear details, including ITF, and DataBar report physical evidence.
 */
final class ResultPresentation {
    static final String NO_DECODED_BARCODES = "No decoded barcodes.";
    final String summary;
    final String text;
    final String completion;
    final List<double[]> polygons = new ArrayList<>();
    final List<CopyableText> copyableTexts = new ArrayList<>();

    /** A decoded result number, format and its exact, unescaped scanner text. */
    static final class CopyableText {
        private final int number;
        private final String label;
        private final String text;

        /**
         * Keeps the original text separate from the result summary.
         *
         * @param number one-based decoded barcode index
         * @param label display label for the family and any physical subtype
         * @param text original scanner text
         */
        CopyableText(final int number, final String label, final String text) {
            this.number = number;
            this.label = label;
            this.text = text;
        }

        /**
         * Returns the original scanner text, without visible replacement markers.
         *
         * @return exact scanner text
         */
        String getText() { return text; }

        /** {@inheritDoc} */
        @Override public String toString() { return "#" + number + " " + label; }
    }

    /**
     * Labels formats without changing the canonical symbology values.
     *
     * @param format canonical symbology
     * @return display label
     */
    static String formatLabel(final Symbology format) {
        switch (format) {
            case MAXICODE: return "MaxiCode";
            case GS1_DATABAR: return "GS1 DataBar";
            case DOTCODE: return "DotCode";
            case HAN_XIN: return "Han Xin Code";
            case EAN_UPC: return "EAN/UPC";
            case QR_CODE: return "QR Code";
            default: return format.name();
        }
    }

    static String itfLabel(final ItfSubtype subtype) {
        switch (subtype) {
            case STANDARD: return "Standard ITF";
            case IATA_2_OF_5: return "IATA 2 of 5";
            case ITF_14: return "ITF-14";
            default: throw new AssertionError(subtype);
        }
    }

    /**
     * Builds text and fitted-corner overlays in normalized image coordinates.
     *
     * @param outcome independent decoding or localization snapshot with outer elapsed time
     */
    ResultPresentation(final AnalysisWorker.Outcome outcome) {
        final StringBuilder out = new StringBuilder();
        if (outcome.decoding.isPresent()) {
            final DecodingResult result = outcome.decoding.get();
            final StringBuilder decodedText = new StringBuilder();
            out.append("Decoded barcodes: ").append(result.getBarcodes().size()).append('\n');
            int i = 0;
            for (final Barcode b : result.getBarcodes()) {
                final double[] corners = b.getCorners();
                polygons.add(corners);
                final BarcodeDetails details = b.getDetails();
                final String family = formatLabel(b.getSymbology());
                final String label = details instanceof ItfDetails
                        ? family + " — " + itfLabel(((ItfDetails) details).getSubtype()) : family;
                out.append("\n#").append(++i).append(' ')
                    .append(label)
                    .append('\n');
                final Optional<String> text = b.getText();
                if (decodedText.length() != 0) decodedText.append("\n\n");
                decodedText.append(family).append('\n');
                if (!text.isPresent()) {
                    decodedText.append("(Text unavailable)");
                } else if (text.get().isEmpty()) {
                    decodedText.append("(Empty text)");
                } else {
                    decodedText.append(text.get());
                }
                out.append("Text available: ").append(text.isPresent()).append('\n');
                if (text.isPresent()) {
                    final String value = text.get();
                    if (details instanceof DataBarDetails) {
                        out.append("Text (visible):\n").append(value.replace("\u001d", "<GS>")).append('\n');
                        copyableTexts.add(new CopyableText(i, label, value));
                    } else if (details instanceof DotCodeDetails || details instanceof HanXinDetails) {
                        out.append("Text (visible): ")
                            .append(escaped(value.replace("\u001d", "<GS>"))).append('\n');
                        copyableTexts.add(new CopyableText(i, label, value));
                    } else {
                        out.append("Text (literal):\n").append(value).append('\n');
                        if (details instanceof EanUpcDetails || details instanceof ItfDetails
                                || details instanceof QRDetails || details instanceof Pdf417Details)
                            copyableTexts.add(new CopyableText(i, label, value));
                    }
                    out.append("Text (escaped): ").append(escaped(value)).append('\n');
                }
                out.append("Bounds: ").append(b.getLeft()).append(',').append(b.getTop())
                    .append(" .. ").append(b.getRight()).append(',').append(b.getBottom())
                    .append(" (exclusive)\nFitted corners: ")
                    .append(Arrays.toString(corners)).append('\n');
                if (details instanceof LinearDetails) {
                    final LinearDetails linear = (LinearDetails) details;
                    out.append("Votes/scanlines: ").append(linear.getVotes()).append('/')
                        .append(linear.getScanlines()).append('\n');
                }
                out.append("Fit error: ").append(b.getFitError()).append('\n');
                if (details instanceof ExactPayloadDetails) {
                    binary(out, ((ExactPayloadDetails) details).getPayloadBytes());
                }
                if (details instanceof DataBarDetails) {
                    dataBar(out, (DataBarDetails) details);
                } else if (details instanceof EanUpcDetails) {
                    final EanUpcDetails retail = (EanUpcDetails) details;
                    out.append("Subtype: ").append(retail.getSubtype().name().replace('_', '-'))
                        .append("\nSupplement: ").append(retail.getSupplement().orElse("None"))
                        .append("\nVotes/scanlines: ").append(retail.getVotes()).append('/')
                        .append(retail.getScanlines()).append('\n');
                } else if (details instanceof ItfDetails) {
                    final ItfDetails itf = (ItfDetails) details;
                    out.append("Votes/scanlines: ").append(itf.getVotes()).append('/')
                        .append(itf.getScanlines()).append('\n');
                } else if (details instanceof QRDetails) {
                    final QRDetails q = (QRDetails) details;
                    out.append("QR subtype: ").append(q.getSubtype()).append('\n');
                    out.append("QR version: ").append(q.getVersion()).append("; EC: ")
                        .append(q.getErrorCorrection()).append("; mask: ").append(q.getMask())
                        .append("; corrected codewords: ").append(q.getCorrectedCodewords())
                        .append("\nFNC1: ").append(q.getFnc1().orElse(0)).append("; application indicator: ")
                        .append(q.getApplicationIndicator().orElse(-1)).append("; sequence index/count/parity: ")
                        .append(q.getSequenceIndex().orElse(-1)).append('/').append(q.getSequenceCount().orElse(0))
                        .append('/').append(q.getSequenceParity().orElse(-1)).append('\n');
                } else if (details instanceof DataMatrixDetails) {
                    final DataMatrixDetails d = (DataMatrixDetails) details;
                    out.append("\nData Matrix rows/columns: ").append(d.getRows()).append('/')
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
                    out.append("\nPDF subtype: ").append(p.getSubtype());
                    out.append("\nPDF variant: ").append(p.getVariant()).append("; rows/columns: ")
                        .append(p.getRows()).append('/').append(p.getColumns())
                        .append("; EC level/parity/corrected: ").append(p.getErrorCorrectionLevel().orElse(-1))
                        .append('/').append(p.getErrorCorrectionCodewords()).append('/')
                        .append(p.getCorrectedCodewords()).append("; ECI: ").append(p.getEci().orElse(-1))
                        .append("; reader initialization: ").append(p.isReaderInitialization())
                        .append('\n');
                    for (final Pdf417Details.EciControl e : p.getEciControls()) {
                        out.append("ECI byte offset/control/assignment: ").append(e.getOffset())
                            .append('/').append(e.getControl()).append('/')
                            .append(e.getAssignment()).append('\n');
                    }
                    final Optional<Pdf417Details.MacroDetails> macroDetails = p.getMacroDetails();
                    if (macroDetails.isPresent()) {
                        final Pdf417Details.MacroDetails macro = macroDetails.get();
                        out.append("Macro segment/file/last: ").append(macro.getSegmentIndex())
                            .append('/').append(macro.getFileId()).append('/')
                            .append(macro.isLastSegment()).append("; raw optional words: ")
                            .append(Arrays.toString(macro.getOptionalFields())).append('\n');
                    }
                } else if (details instanceof AztecDetails) {
                    final AztecDetails a = (AztecDetails) details;
                    out.append("\nAztec variant: ").append(a.isCompact() ? "Compact" : "Full-Range")
                        .append("; layers: ").append(a.getLayers())
                        .append("; data codewords: ").append(a.getDataCodewords())
                        .append("; corrected payload/mode codewords: ")
                        .append(a.getCorrectedCodewords()).append('/')
                        .append(a.getModeCorrectedCodewords()).append('\n');
                    for (final AztecDetails.EciControl e : a.getEciControls()) {
                        out.append("ECI byte offset/assignment: ").append(e.getOffset())
                            .append('/').append(e.getAssignment()).append('\n');
                    }
                    out.append("GS1: ").append(a.isGs1()).append("; reader initialization: ")
                        .append(a.isReaderInitialization()).append("; append index/count: ")
                        .append(a.getSequenceIndex().orElse(-1)).append('/').append(a.getSequenceCount().orElse(0))
                        .append('\n');
                    final Optional<byte[]> appendId = a.getSequenceIdBytes();
                    if (appendId.isPresent()) {
                        final byte[] id = appendId.get();
                        out.append("Append identifier — ");
                        binary(out, id);
                        out.append('\n');
                    }
                } else if (details instanceof MaxiCodeDetails) {
                    final MaxiCodeDetails m = (MaxiCodeDetails) details;
                    out.append("\nMaxiCode mode: ").append(m.getMode());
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
                    final DotCodeDetails dotcode = (DotCodeDetails) details;
                    out.append("\nDotCode rows/columns: ").append(dotcode.getRows()).append('/')
                        .append(dotcode.getColumns()).append("; mask: ").append(dotcode.getMask())
                        .append("; corrected codewords: ").append(dotcode.getCorrectedCodewords())
                        .append("\nGS1: ").append(dotcode.isGs1()).append("; reader programming: ")
                        .append(dotcode.isReaderProgramming()).append('\n');
                    dotcode.getMacroFormat().ifPresent((final String value) ->
                        out.append("Macro: ").append(value).append('\n'));
                    if (dotcode.getSequenceCount().isPresent()) {
                        out.append("Append index/count: ").append(dotcode.getSequenceIndex().getAsInt())
                            .append('/').append(dotcode.getSequenceCount().getAsInt()).append('\n');
                    }
                    for (final AztecDetails.EciControl e : dotcode.getEciControls()) {
                        out.append("ECI byte offset/assignment: ").append(e.getOffset())
                            .append('/').append(e.getAssignment()).append('\n');
                    }
                } else if (details instanceof HanXinDetails) {
                    final HanXinDetails hanXin = (HanXinDetails) details;
                    out.append("\nHan Xin version/level: ").append(hanXin.getVersion()).append('/')
                        .append(hanXin.getLevel()).append("; mask: ").append(hanXin.getMask())
                        .append("; corrected codewords: ").append(hanXin.getCorrectedCodewords())
                        .append("\nGS1: ").append(hanXin.isGs1()).append('\n');
                    for (final HanXinDetails.EciControl e : hanXin.getEciControls()) {
                        out.append("ECI byte offset/assignment: ").append(e.getByteOffset())
                            .append('/').append(e.getAssignment()).append('\n');
                    }
                }
            }
            summary = decodedText.length() == 0 ? NO_DECODED_BARCODES : decodedText.toString();
            completion = status(out, result.isComplete(), result.getStopReason().map(Enum::name).orElse("Not present"),
                    result.getElapsedMs(), outcome.outerMs);
            out.append(String.format(Locale.ROOT, "Localization API: %.3f ms%n",
                    result.getLocalizationMs()));
        } else {
            summary = "Geometry only; no decoding performed.";
            final LocalizationResult result = outcome.localization.get();
            out.append("Regions: ").append(result.getRegions().size())
                .append(" (geometry only; no decoding performed)\n");
            int i = 0;
            for (final Region r : result.getRegions()) {
                final double[] corners = r.getCorners();
                polygons.add(corners);
                out.append("\n#").append(++i).append(" Bounds: ").append(r.getLeft()).append(',')
                    .append(r.getTop()).append(" .. ").append(r.getRight()).append(',')
                    .append(r.getBottom()).append(" (exclusive)\nFitted corners: ")
                    .append(Arrays.toString(corners)).append('\n');
            }
            completion = status(out, result.isComplete(), result.getStopReason().map(Enum::name).orElse("Not present"),
                    result.getElapsedMs(), outcome.outerMs);
        }
        text = out.toString();
    }

    /**
     * Appends DataBar layout, linkage, boundaries, physical evidence and separate packets.
     *
     * @param out display text accumulator
     * @param details decoded DataBar metadata
     */
    private static void dataBar(final StringBuilder out, final DataBarDetails details) {
        out.append("DataBar layout: ").append(details.getLayout())
            .append("; primary data rows: ").append(details.getDataRows()).append('\n');
        switch (details.getLinkage()) {
            case STANDALONE: out.append("Standalone"); break;
            case LINKED_UNREAD: out.append("Linked component unread — primary only"); break;
            case CC_A: out.append("CC-A"); break;
            case CC_B: out.append("CC-B"); break;
            default: throw new AssertionError(details.getLinkage());
        }
        out.append("\nPrimary byte length: ").append(details.getPrimaryLength()).append('\n');
        details.getSecondaryOffset().ifPresent((final int offset) ->
            out.append("Secondary byte offset: ").append(offset).append('\n'));
        out.append("Votes/scanlines: ").append(details.getVotes()).append('/')
            .append(details.getScanlines()).append('\n');
        for (final DataBarDetails.Packet packet : details.getExtraPackets()) {
            out.append("Additional packet ").append(packet.getIdentifier()).append(" — ");
            binary(out, packet.getBytes());
            out.append('\n');
        }
    }

    /**
     * Appends counted bytes as hexadecimal and unsigned decimal without guessing text.
     *
     * @param out display text accumulator
     * @param bytes exact payload bytes
     */
    private static void binary(final StringBuilder out, final byte[] bytes) {
        out.append("Exact binary length: ").append(bytes.length).append(" bytes\nHex: ");
        for (final byte value : bytes) {
            final int unsigned = value & 255;
            out.append("0123456789ABCDEF".charAt(unsigned >>> 4))
                .append("0123456789ABCDEF".charAt(unsigned & 15)).append(' ');
        }
        out.append("\nUnsigned bytes: ");
        for (int i = 0; i < bytes.length; i++) {
            if (i != 0) out.append(',');
            out.append(bytes[i] & 255);
        }
    }

    /**
     * Appends independent completion, stop reason and API versus worker timings.
     *
     * @param out display text accumulator
     * @param complete caller-supplied completion fact
     * @param stop stop reason
     * @param api public API elapsed milliseconds
     * @param outer outer worker-call elapsed milliseconds
     * @return completion summary for the status bar
     */
    private static String status(final StringBuilder out, final boolean complete, final String stop,
            final double api, final double outer) {
        final String summary = (complete ? "Complete" : "Partial / incomplete") + "; stop: " + stop;
        out.append('\n').append(summary).append('\n').append(String.format(Locale.ROOT,
                "API elapsed: %.3f ms; worker call elapsed: %.3f ms%n", api, outer));
        return summary;
    }

    /**
     * Makes control characters visible while retaining printable Unicode text.
     *
     * @param text available decoded text
     * @return quoted display text with control characters escaped
     */
    static String escaped(final String text) {
        final StringBuilder out = new StringBuilder("\"");
        for (int i = 0; i < text.length(); i++) {
            final char c = text.charAt(i);
            if (c == '"' || c == '\\') out.append('\\').append(c);
            else if (Character.isISOControl(c)) {
                out.append(String.format(Locale.ROOT, "\\u%04x", (int) c));
            } else out.append(c);
        }
        return out.append('"').toString();
    }
}
