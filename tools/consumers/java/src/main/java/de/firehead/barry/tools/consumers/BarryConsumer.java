// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.tools.consumers;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.List;
import java.util.Locale;
import java.util.Optional;
import java.util.OptionalInt;
import java.util.OptionalLong;
import de.firehead.barry.symbologies.EanUpcSubtype;
import de.firehead.barry.symbologies.ItfSubtype;
import de.firehead.barry.symbologies.QrSubtype;
import de.firehead.barry.input.symbologies.EanUpcOptions;
import de.firehead.barry.input.symbologies.EanUpcOptions.SupplementPolicy;
import de.firehead.barry.input.SymbologySelection;
import de.firehead.barry.output.EanUpcDetails;
import de.firehead.barry.output.ExactPayloadDetails;
import de.firehead.barry.output.ItfDetails;
import de.firehead.barry.output.Barcode;
import de.firehead.barry.output.DecodingResult;
import de.firehead.barry.Scanner;
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.RegionDecoder;
import de.firehead.barry.input.LocalizationOptions;
import de.firehead.barry.output.LocalizationResult;
import de.firehead.barry.output.LocalizationStop;
import de.firehead.barry.Region;
import de.firehead.barry.internal.NativeBridge;
import de.firehead.barry.output.QRDetails;
import de.firehead.barry.output.DataMatrixDetails;
import de.firehead.barry.output.Pdf417Details;
import de.firehead.barry.output.AztecDetails;
import de.firehead.barry.output.LinearDetails;
import de.firehead.barry.output.MaxiCodeDetails;
import de.firehead.barry.output.DataBarDetails;
import de.firehead.barry.output.DotCodeDetails;
import de.firehead.barry.output.HanXinDetails;
import de.firehead.barry.input.DecodeOptions;
import de.firehead.barry.input.ExecutionOptions;
import de.firehead.barry.output.ExecutionInfo;
import de.firehead.barry.symbologies.Symbology;
import java.util.EnumSet;
import java.util.Set;
import de.firehead.barry.input.symbologies.SymbologyOptions;
import de.firehead.barry.internal.SelectionWords;

/**
 * Line-oriented protocol-11 consumer of the installed Java/JNI library.
 *
 * <p>Each UTF-8 input record contains tab-separated width, height, byte stride,
 * millisecond budget, family mask, EAN/UPC subtype mask, supplement policy,
 * ITF subtype mask, minimum and maximum (-1 if unbounded), then QR, PDF417 and DataBar subtype
 * masks, the DataBar linked-component word (0 or 1), region cap and absolute raw-image path.
 * Pixels are unsigned grayscale bytes (0 black, 255 white), in top-to-bottom
 * rows; padding is described by stride, not interpreted as image content.
 * {@code --decode-regions} adds an absolute UTF-8 JSON path containing arrays
 * of eight corner coordinates in that same image coordinate system.
 *
 * <p>A zero budget is unlimited; nonnegative Java longs are preserved. Stdout
 * carries JSON responses, including per-record errors, rather than diagnostics.
 * Wire masks use explicit IDs, independent of enum ordinals.
 */
public final class BarryConsumer implements AutoCloseable {
    private enum Mode { SCAN, LOCALIZE, SUPPLIED }
    private static final byte[] EMPTY_BYTES = new byte[0];
    private static final int RAW_PROTOCOL_VERSION = 11;
    private static final int OPTIONS_CONTRACT_VERSION = 6;
    private static final int NATIVE_MASK = 0xfee70;
    private final Mode mode;
    private final Optional<Scanner> scanner;
    private final Optional<RegionDecoder> decoder;

    /**
     * Creates the single native owner for the selected protocol operation.
     *
     * @param mode operation performed by the reusable owner
     * @param participants caller-inclusive participant limit, or empty for automatic allocation
     */
    private BarryConsumer(final Mode mode, final OptionalInt participants) {
        this.mode = mode;
        final ExecutionOptions execution = ExecutionOptions.builder().maxParticipants(participants).build();
        scanner = mode == Mode.SUPPLIED ? Optional.empty() : Optional.of(new Scanner(execution));
        decoder = mode == Mode.SUPPLIED ? Optional.of(new RegionDecoder(execution)) : Optional.empty();
    }
    /**
     * {@inheritDoc}
     *
     * <p>Releases the native owner selected for this consumer's operation mode.
     */
    @Override public void close() {
        scanner.ifPresent(Scanner::close);
        decoder.ifPresent(RegionDecoder::close);
    }
    /**
     * Rejects an inconsistent decoded snapshot or selftest observation.
     *
     * @param condition required result invariant
     * @param message failure diagnostic
     * @throws IllegalStateException if the required invariant fails
     */
    private static void require(final boolean condition, final String message) {
        if (!condition) throw new IllegalStateException(message);
    }
    /**
     * Builds a repeated counted-text selftest input.
     *
     * @param value text to repeat
     * @param count number of repetitions
     * @return repeated text
     */
    private static String repeat(final String value, final int count) {
        final StringBuilder result = new StringBuilder(Math.multiplyExact(value.length(), count));
        for (int i = 0; i < count; i++) result.append(value);
        return result.toString();
    }
    // Escape UTF-16 code units, including unpaired surrogates, so JSON framing
    // never depends on the stdout encoder's replacement-character behavior.
    /**
     * Quotes UTF-16 code units without relying on stdout replacement encoding.
     *
     * @param value UTF-16 string to escape
     * @return a JSON string literal
     */
    private static String quote(final String value) {
        final StringBuilder out = new StringBuilder("\"");
        for (int i = 0; i < value.length(); i++) {
            final char c = value.charAt(i);
            if (c == '"') out.append("\\\"");
            else if (c == '\\') out.append("\\\\");
            else if (c < 32 || c == 127 || Character.isSurrogate(c)) {
                out.append("\\u");
                for (int shift = 12; shift >= 0; shift -= 4) out.append("0123456789abcdef".charAt((c >> shift) & 15));
            } else out.append(c);
        }
        return out.append('"').toString();
    }
    /**
     * Serializes eight finite fitted corner coordinates.
     *
     * @param corners eight finite x/y coordinates
     * @return JSON coordinate array
     * @throws IllegalStateException if coordinates are not eight finite values
     */
    private static String cornersJson(final double[] corners) {
        require(corners.length == 8, "invalid output geometry");
        for (final double x : corners) require(Double.isFinite(x), "non-finite output geometry");
        return Arrays.toString(corners);
    }
    /**
     * Converts a stop enum to its protocol spelling.
     *
     * @param stop stop reason
     * @return lowercase protocol stop reason
     */
    private static String stop(final Optional<LocalizationStop> stop) {
        return stop.orElseThrow(() -> new IllegalStateException("missing native stop reason"))
            .name().toLowerCase(Locale.ROOT);
    }
    // Validate the result boundary independently of decoding: counted Unicode
    // matrix text and restricted linear alphabets have different contracts.
    /**
     * Validates counted Unicode, DataBar scan data or the selected linear alphabet and capacity.
     *
     * @param text counted decoded text
     * @param symbology explicit format name
     * @return whether the text meets the selected format contract
     */
    private static boolean validText(final String text, final String symbology) {
        if (text == null || symbology == null) return false;
        if (symbology.equals("GS1_DATABAR")) {
            if (text.isEmpty() || text.length() > 512 || text.charAt(0) < '0'
                    || text.charAt(0) > '9') return false;
            int previous = 0;
            for (int i = 0; i < text.length(); i++) {
                final char value = text.charAt(i);
                if (!(value >= ' ' && value <= '~' || value == 0x1d && previous != 0x1d))
                    return false;
                previous = value;
            }
            return previous != 0x1d;
        }
        if (symbology.equals("QR_CODE") || symbology.equals("DATA_MATRIX")
                || symbology.equals("PDF417")
                || symbology.equals("AZTEC") || symbology.equals("MAXICODE")
                || symbology.equals("DOTCODE") || symbology.equals("HAN_XIN")) {
            final int limit = symbology.equals("DOTCODE") ? 7370
                    : symbology.equals("HAN_XIN") ? 13056 : 8192;
            int bytes = 0;
            for(int i=0;i<text.length();i++) {
                final char c=text.charAt(i);
                if(c<128)bytes++;
                else if(c<2048)bytes+=2;
                else if(Character.isHighSurrogate(c)) {
                    if(++i>=text.length() || !Character.isLowSurrogate(text.charAt(i)))return false;
                    bytes+=4;
                } else if(Character.isLowSurrogate(c))return false;
                else bytes+=3;
                if(bytes>limit)return false;
            }
            return true;
        }
        if(text.isEmpty())return false;
        if (symbology.equals("ITF")) return text.length() <= 128 && asciiDigits(text);
        switch(symbology) {
            case "EAN_UPC": if(text.length()<8 || text.length()>18)return false; break;
            case "CODE_128": break;
            case "CODE_39": if(text.length()<1 || text.length()>64)return false; break;
            case "CODE_93": if(text.length()<1 || text.length()>120)return false; break;
            default: return false;
        }
        final boolean numeric=symbology.equals("EAN_UPC");
        final boolean code39=symbology.equals("CODE_39");
        final boolean code93=symbology.equals("CODE_93");
        int bytes=0;
        for(int i=0;i<text.length();i++) {
            final char value=text.charAt(i);
            if(value>255)return false;
            if(numeric && (value<'0' || value>'9'))return false;
            if(code39 && "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-. $/+%".indexOf(value)<0)return false;
            if(code93 && value>127)return false;
            bytes+=value<128?1:2;
        }
        return bytes<=256;
    }

    private static boolean asciiDigits(final String value) {
        for (int i = 0; i < value.length(); i++) {
            final char ch = value.charAt(i);
            if (ch < '0' || ch > '9') return false;
        }
        return true;
    }

    private static boolean validItfText(final String text, final ItfSubtype subtype) {
        if (!validText(text, "ITF")) return false;
        final int length = text.length();
        int checksum = 0;
        if (length == 14) {
            for (int i = 0; i < length; i++)
                checksum += (text.charAt(i) - '0') * (i % 2 == 0 ? 3 : 1);
        }
        final boolean gtin14 = length == 14 && checksum % 10 == 0;
        switch (subtype) {
            case STANDARD: return length % 2 == 0 && !gtin14;
            case IATA_2_OF_5: return length <= 81;
            case ITF_14: return gtin14;
            default: return false;
        }
    }
    /**
     * Serializes typed QR details without inventing linear evidence.
     *
     * @param barcode independent barcode snapshot
     * @return QR metadata object or the JSON literal {@code null}
     */
    private static String qrJson(final Barcode barcode) {
        if (!(barcode.getDetails() instanceof QRDetails)) return "null";
        final QRDetails q = (QRDetails) barcode.getDetails();
        return "{\"subtype\":" + quote(q.getSubtype().name()) + ",\"version\":" + q.getVersion()
            + ",\"error_correction\":" + quote(q.getErrorCorrection())
            + ",\"mask\":" + q.getMask() + ",\"corrected_codewords\":" + q.getCorrectedCodewords()
            + ",\"fnc1\":" + q.getFnc1().orElse(0)
            + ",\"application_indicator\":" + q.getApplicationIndicator().orElse(-1)
            + ",\"sequence_index\":" + q.getSequenceIndex().orElse(-1)
            + ",\"sequence_count\":" + q.getSequenceCount().orElse(0)
            + ",\"sequence_parity\":" + q.getSequenceParity().orElse(-1) + "}";
    }
    /**
     * Serializes exact unsigned Data Matrix bytes and independent text availability.
     *
     * @param b independent barcode snapshot
     * @return Data Matrix metadata object or the JSON literal {@code null}
     */
    private static String dmJson(final Barcode b) {
        if (!(b.getDetails() instanceof DataMatrixDetails)) return "null";
        final DataMatrixDetails d = (DataMatrixDetails) b.getDetails();
        final StringBuilder out = new StringBuilder();
        appendMessageFields(out, d);
        return out.append(",\"rows\":").append(d.getRows()).append(",\"columns\":").append(d.getColumns())
            .append(",\"eci\":").append(d.getEci().orElse(-1)).append(",\"gs1\":").append(d.isGs1())
            .append(",\"corrected_codewords\":").append(d.getCorrectedCodewords())
            .append(",\"macro\":").append(d.getMacro().orElse(0))
            .append(",\"sequence_index\":").append(d.getSequenceIndex().orElse(-1))
            .append(",\"sequence_count\":").append(d.getSequenceCount().orElse(0))
            .append(",\"sequence_file_id\":").append(d.getSequenceFileId().orElse(-1))
            .append(",\"reader_programming\":").append(d.isReaderProgramming())
            .append(",\"fnc1_position\":").append(d.getFnc1Position().orElse(0))
            .append(",\"application_indicator\":").append(d.getApplicationIndicator().orElse(-1))
            .append('}').toString();
    }

    /**
     * Serializes exact PDF bytes, ordered ECI triples and optional Macro fields.
     *
     * @param b independent barcode snapshot
     * @return protocol metadata object, or the JSON literal {@code null}
     */
    private static String pdfJson(final Barcode b) {
        if (!(b.getDetails() instanceof Pdf417Details)) return "null";
        final Pdf417Details p = (Pdf417Details) b.getDetails();
        final StringBuilder out = new StringBuilder();
        appendMessageFields(out, p);
        final String variant = p.getVariant() == Pdf417Details.Variant.FULL ? "full"
            : p.getVariant() == Pdf417Details.Variant.COMPACT ? "compact" : "micro";
        out.append(",\"variant\":").append(quote(variant))
            .append(",\"rows\":").append(p.getRows()).append(",\"columns\":").append(p.getColumns())
            .append(",\"error_correction_level\":");
        appendNullableInt(out, p.getErrorCorrectionLevel());
        out.append(",\"error_correction_codewords\":").append(p.getErrorCorrectionCodewords())
            .append(",\"corrected_codewords\":").append(p.getCorrectedCodewords()).append(",\"eci\":");
        appendNullableInt(out, p.getEci());
        out.append(",\"eci_controls\":[");
        final Pdf417Details.EciControl[] controls = p.getEciControls();
        for (int i = 0; i < controls.length; i++) {
            if (i != 0) out.append(',');
            out.append('[').append(controls[i].getOffset()).append(',')
                .append(controls[i].getControl()).append(',').append(controls[i].getAssignment())
                .append(']');
        }
        out.append("],\"reader_initialization\":").append(p.isReaderInitialization())
            .append(",\"macro_info\":");
        final Optional<Pdf417Details.MacroDetails> macro = p.getMacroDetails();
        if (!macro.isPresent()) out.append("null");
        else {
            final Pdf417Details.MacroDetails m = macro.get();
            out.append("{\"segment_index\":").append(m.getSegmentIndex())
                .append(",\"file_id\":").append(quote(m.getFileId()))
                .append(",\"last_segment\":").append(m.isLastSegment())
                .append(",\"optional_fields\":[");
            final int[] words = m.getOptionalFields();
            for (int i = 0; i < words.length; i++) {
                if (i != 0) out.append(',');
                out.append(words[i]);
            }
            out.append("]}");
        }
        return out.append('}').toString();
    }

    /** Serialize the validated DTO with two unsigned counted byte arrays. */
    private static void appendAztecJson(final StringBuilder out, final Barcode b) {
        if (!(b.getDetails() instanceof AztecDetails)) {
            require(b.getSymbology() != Symbology.AZTEC, "missing Aztec metadata");
            out.append("null");
            return;
        }
        final AztecDetails a = (AztecDetails) b.getDetails();
        require(b.getSymbology() == Symbology.AZTEC && a.isTextAvailable() == b.getText().isPresent(),
            "invalid Aztec details tag or text");
        appendMessageFields(out, a);
        out.append(",\"compact\":").append(a.isCompact())
            .append(",\"layers\":").append(a.getLayers())
            .append(",\"data_codewords\":").append(a.getDataCodewords())
            .append(",\"corrected_codewords\":").append(a.getCorrectedCodewords())
            .append(",\"mode_corrected_codewords\":").append(a.getModeCorrectedCodewords())
            .append(",\"eci_controls\":[");
        final AztecDetails.EciControl[] controls = a.getEciControls();
        for (int i = 0; i < controls.length; i++) {
            if (i != 0) out.append(',');
            out.append('[').append(controls[i].getOffset()).append(',')
                .append(controls[i].getAssignment()).append(']');
        }
        out.append("],\"gs1\":").append(a.isGs1())
            .append(",\"reader_initialization\":").append(a.isReaderInitialization())
            .append(",\"sequence_index\":").append(a.getSequenceIndex().orElse(-1))
            .append(",\"sequence_count\":").append(a.getSequenceCount().orElse(0))
            .append(",\"sequence_id_bytes\":");
        appendBytes(out, a.getSequenceIdBytes().orElse(EMPTY_BYTES));
        out.append('}');
    }

    /** Serializes exact MaxiCode evidence; the common text is never used to rebuild bytes. */
    private static void appendMaxiCodeJson(final StringBuilder out, final Barcode b) {
        if (!(b.getDetails() instanceof MaxiCodeDetails)) {
            require(b.getSymbology() != Symbology.MAXICODE, "missing MaxiCode metadata");
            out.append("null");
            return;
        }
        final MaxiCodeDetails m = (MaxiCodeDetails) b.getDetails();
        require(b.getSymbology() == Symbology.MAXICODE && m.isTextAvailable() == b.getText().isPresent(),
            "invalid MaxiCode details tag or text");
        appendMessageFields(out, m);
        out.append(",\"mode\":").append(m.getMode())
            .append(",\"postal_code\":").append(nullableString(m.getPostalCode()))
            .append(",\"country_code\":").append(nullableString(m.getCountryCode()))
            .append(",\"service_class\":").append(nullableString(m.getServiceClass()))
            .append(",\"primary_corrected_codewords\":").append(m.getPrimaryCorrectedCodewords())
            .append(",\"secondary_corrected_codewords\":").append(m.getSecondaryCorrectedCodewords())
            .append(",\"eci_controls\":[");
        final MaxiCodeDetails.EciControl[] controls = m.getEciControls();
        for (int i = 0; i < controls.length; i++) {
            if (i != 0) out.append(',');
            out.append('[').append(controls[i].getOffset()).append(',')
                .append(controls[i].getAssignment()).append(']');
        }
        out.append("],\"sequence_index\":").append(m.getSequenceIndex().orElse(-1))
            .append(",\"sequence_count\":").append(m.getSequenceCount().orElse(0)).append('}');
    }

    /** Serializes DataBar byte offsets and separate additional transmissions independently. */
    private static void appendDataBarJson(final StringBuilder out, final Barcode barcode) {
        if (!(barcode.getDetails() instanceof DataBarDetails)) {
            require(barcode.getSymbology() != Symbology.GS1_DATABAR, "missing DataBar metadata");
            out.append("null");
            return;
        }
        require(barcode.getSymbology() == Symbology.GS1_DATABAR && barcode.getText().isPresent(),
                "invalid DataBar details tag or text");
        final DataBarDetails dataBar = (DataBarDetails) barcode.getDetails();
        out.append("{\"layout\":").append(quote(dataBar.getLayout().name()))
            .append(",\"data_rows\":").append(dataBar.getDataRows())
            .append(",\"linkage\":").append(quote(dataBar.getLinkage().name()))
            .append(",\"primary_length\":").append(dataBar.getPrimaryLength())
            .append(",\"secondary_offset\":");
        appendNullableInt(out, dataBar.getSecondaryOffset());
        out.append(",\"extra_packets\":[");
        boolean first = true;
        for (final DataBarDetails.Packet packet : dataBar.getExtraPackets()) {
            if (!first) out.append(',');
            first = false;
            out.append("{\"identifier\":").append(quote(packet.getIdentifier()))
                .append(",\"bytes\":");
            appendBytes(out, packet.getBytes());
            out.append('}');
        }
        out.append("]}");
    }

    /** Serializes DotCode scanner bytes and controls independently of Unicode presentation. */
    private static void appendDotCodeJson(final StringBuilder out, final Barcode barcode) {
        if (!(barcode.getDetails() instanceof DotCodeDetails)) {
            require(barcode.getSymbology() != Symbology.DOTCODE, "missing DotCode metadata");
            out.append("null");
            return;
        }
        final DotCodeDetails details = (DotCodeDetails) barcode.getDetails();
        require(barcode.getSymbology() == Symbology.DOTCODE
                && details.isTextAvailable() == barcode.getText().isPresent(),
                "invalid DotCode details tag or text");
        appendMessageFields(out, details);
        out.append(",\"rows\":").append(details.getRows())
            .append(",\"columns\":").append(details.getColumns())
            .append(",\"mask\":").append(details.getMask())
            .append(",\"corrected_codewords\":").append(details.getCorrectedCodewords())
            .append(",\"gs1\":").append(details.isGs1())
            .append(",\"reader_programming\":").append(details.isReaderProgramming())
            .append(",\"macro_format\":").append(nullableString(details.getMacroFormat()))
            .append(",\"eci_controls\":[");
        final AztecDetails.EciControl[] controls = details.getEciControls();
        for (int i = 0; i < controls.length; i++) {
            if (i != 0) out.append(',');
            out.append('[').append(controls[i].getOffset()).append(',')
                .append(controls[i].getAssignment()).append(']');
        }
        out.append("],\"sequence_index\":");
        appendNullableInt(out, details.getSequenceIndex());
        out.append(",\"sequence_count\":");
        appendNullableInt(out, details.getSequenceCount());
        out.append('}');
    }

    /** Serializes Han Xin exact bytes and ordered, possibly repeated or trailing ECI controls. */
    private static void appendHanXinJson(final StringBuilder out, final Barcode barcode) {
        if (!(barcode.getDetails() instanceof HanXinDetails)) {
            require(barcode.getSymbology() != Symbology.HAN_XIN, "missing Han Xin metadata");
            out.append("null");
            return;
        }
        final HanXinDetails details = (HanXinDetails) barcode.getDetails();
        require(barcode.getSymbology() == Symbology.HAN_XIN
                && details.isTextAvailable() == barcode.getText().isPresent(),
                "invalid Han Xin details tag or text");
        appendMessageFields(out, details);
        out.append(",\"version\":").append(details.getVersion())
            .append(",\"level\":").append(details.getLevel())
            .append(",\"mask\":").append(details.getMask())
            .append(",\"corrected_codewords\":").append(details.getCorrectedCodewords())
            .append(",\"gs1\":").append(details.isGs1())
            .append(",\"eci_controls\":[");
        final HanXinDetails.EciControl[] controls = details.getEciControls();
        for (int i = 0; i < controls.length; i++) {
            if (i != 0) out.append(',');
            out.append('[').append(controls[i].getByteOffset())
                .append(',').append(controls[i].getAssignment()).append(']');
        }
        out.append("]}");
    }

    private static String nullableString(final Optional<String> value) {
        return value.isPresent() ? quote(value.get()) : "null";
    }

    private static void appendNullableInt(final StringBuilder out, final OptionalInt value) {
        if (value.isPresent()) out.append(value.getAsInt());
        else out.append("null");
    }

    /** Opens the family metadata object without interpreting counted message bytes as text. */
    private static void appendMessageFields(final StringBuilder out, final ExactPayloadDetails details) {
        out.append("{\"payload_bytes\":");
        appendBytes(out, details.getPayloadBytes());
        out.append(",\"has_text\":").append(details.isTextAvailable());
    }

    private static void appendBytes(final StringBuilder out, final byte[] bytes) {
        out.append('[');
        for (int i = 0; i < bytes.length; i++) {
            if (i != 0) out.append(',');
            out.append(bytes[i] & 255);
        }
        out.append(']');
    }

    /**
     * Serializes the unchanged execution counters.
     *
     * @param e execution snapshot
     * @return protocol execution object
     */
    private static String executionJson(final ExecutionInfo e) {
        return "{\"available_cpus\":"+e.getAvailableCpus()+",\"participant_limit\":"+e.getParticipantLimit()
            +",\"pool_helpers\":"+e.getPoolHelpers()+",\"participants_used\":"+e.getParticipantsUsed()
            +",\"peak_participants\":"+e.getPeakParticipants()+"}";
    }

    /** Serializes only the validated selection submitted to the actual operation. */
    private static String requestOptionsJson(final OptionalLong budget, final int maxRegions,
                                             final SymbologySelection selection) {
        final SelectionWords words = SelectionWords.wordsOf(selection);
        return "{\"protocol_version\":" + RAW_PROTOCOL_VERSION
            + ",\"options_contract\":" + OPTIONS_CONTRACT_VERSION
            + ",\"budget_ms\":" + budget.orElse(0)
            + ",\"enabled_mask\":" + words.enabledMask
            + ",\"ean_upc_subtypes\":" + words.eanUpcSubtypes
            + ",\"supplement_policy\":" + words.supplementPolicy
            + ",\"itf_subtypes\":" + words.itfSubtypes
            + ",\"itf_min_length\":" + words.itfMinLength
            + ",\"itf_max_length\":" + words.itfMaxLength
            + ",\"qr_subtypes\":" + words.qrSubtypes
            + ",\"pdf417_subtypes\":" + words.pdf417Subtypes
            + ",\"databar_subtypes\":" + words.dataBarSubtypes
            + ",\"databar_read_linked_component\":" + words.dataBarReadLinkedComponent
            + ",\"max_regions\":" + maxRegions + "}";
    }

    /** Derives the nullable retail object only from a verified typed barcode. */
    private static String eanUpcJson(final Barcode barcode, final String text) {
        if (!(barcode.getDetails() instanceof EanUpcDetails)) {
            require(barcode.getSymbology() != Symbology.EAN_UPC, "missing EAN/UPC metadata");
            return "null";
        }
        final EanUpcDetails info = (EanUpcDetails) barcode.getDetails();
        final EanUpcSubtype subtype = info.getSubtype();
        final int primaryLength = subtype == EanUpcSubtype.EAN_13 ? 13
            : subtype == EanUpcSubtype.UPC_A ? 12 : 8;
        final Optional<String> supplement = info.getSupplement();
        final int length = supplement.isPresent() ? supplement.get().length() : 0;
        require(barcode.getSymbology() == Symbology.EAN_UPC && text.length() == primaryLength + length
            && (!supplement.isPresent() || (length == 2 || length == 5) && text.endsWith(supplement.get())),
            "invalid EAN/UPC metadata");
        return "{\"subtype\":" + quote(subtype.name()) + ",\"supplement\":" + nullableString(supplement) + "}";
    }

    private static String itfJson(final Barcode barcode, final String text) {
        if (!(barcode.getDetails() instanceof ItfDetails)) {
            require(barcode.getSymbology() != Symbology.ITF, "missing ITF metadata");
            return "null";
        }
        final ItfDetails details = (ItfDetails) barcode.getDetails();
        require(barcode.getSymbology() == Symbology.ITF && validItfText(text, details.getSubtype())
            && details.getVotes() >= 2 && details.getVotes() <= details.getScanlines()
            && details.getScanlines() <= 21, "invalid ITF metadata");
        return "{\"subtype\":" + quote(details.getSubtype().name()) + "}";
    }

    private static String decodingResponse(final DecodingResult result, final double outer,
            final OptionalLong budget, final int cap, final SymbologySelection selection) {
        final SelectionWords words = SelectionWords.wordsOf(selection);
        for (final Barcode barcode : result.getBarcodes()) {
            if (words.dataBarReadLinkedComponent == 0 && barcode.getDetails() instanceof DataBarDetails) {
                final DataBarDetails.Linkage linkage = ((DataBarDetails) barcode.getDetails()).getLinkage();
                require(linkage != DataBarDetails.Linkage.CC_A && linkage != DataBarDetails.Linkage.CC_B,
                    "DataBar linked component outside original selection");
            }
            if (!(barcode.getDetails() instanceof ItfDetails)) continue;
            final ItfDetails details = (ItfDetails) barcode.getDetails();
            final int length = barcode.getText().orElse("").length();
            require(SelectionWords.has(words.enabledMask, Symbology.ITF.getId())
                && SelectionWords.has(words.itfSubtypes, details.getSubtype().getId())
                && length >= words.itfMinLength && (words.itfMaxLength == -1 || length <= words.itfMaxLength),
                "ITF result outside original selection");
        }
        return recordsJson(result, outer, Optional.of(requestOptionsJson(budget, cap, selection)));
    }
    // Serialize independent result snapshots; never infer completion from an empty
    // list, because deadline results can legitimately contain no barcodes.
    /**
     * Serializes independent decoding facts without inferring completion from list contents.
     *
     * @param result independent operation snapshot
     * @param outer outer worker-call elapsed milliseconds
     * @param submittedOptions actual options for a raw reply; empty only for record self-tests
     * @return protocol decoding response
     */
    private static String recordsJson(final DecodingResult result, final double outer,
                                      final Optional<String> submittedOptions) {
        require(Double.isFinite(result.getElapsedMs()) && Double.isFinite(result.getLocalizationMs()), "non-finite timing");
        final StringBuilder out = new StringBuilder("{\"barcodes\":[");
        for (int i = 0; i < result.getBarcodes().size(); i++) {
            final Barcode b = result.getBarcodes().get(i);
            final Optional<String> presentation = b.getText();
            final String text = presentation.orElse("");
            require(presentation.isPresent() == b.getDetails().isTextAvailable()
                && (b.getSymbology() == Symbology.ITF || validText(text,b.getSymbology().name()))
                && Double.isFinite(b.getFitError()) && b.getFitError()>=0, "invalid barcode output");
            if (i != 0) out.append(',');
            final int votes;
            final int scanlines;
            if (b.getDetails() instanceof DataBarDetails) {
                final DataBarDetails details = (DataBarDetails) b.getDetails();
                votes = details.getVotes();
                scanlines = details.getScanlines();
            } else if (b.getDetails() instanceof EanUpcDetails) {
                final EanUpcDetails details = (EanUpcDetails) b.getDetails();
                votes = details.getVotes();
                scanlines = details.getScanlines();
            } else if (b.getDetails() instanceof ItfDetails) {
                final ItfDetails details = (ItfDetails) b.getDetails();
                votes = details.getVotes();
                scanlines = details.getScanlines();
            } else if (b.getDetails() instanceof LinearDetails) {
                final LinearDetails details = (LinearDetails) b.getDetails();
                votes = details.getVotes();
                scanlines = details.getScanlines();
            } else {
                votes = 1;
                scanlines = 0;
            }
            out.append("{\"text\":").append(quote(text)).append(",\"symbology\":").append(quote(b.getSymbology().name()))
                .append(",\"left\":").append(b.getLeft()).append(",\"top\":").append(b.getTop())
                .append(",\"right\":").append(b.getRight()).append(",\"bottom\":").append(b.getBottom())
                .append(",\"corners\":").append(cornersJson(b.getCorners()))
                .append(",\"votes\":").append(votes).append(",\"scanlines\":").append(scanlines)
                .append(",\"fit_error\":").append(b.getFitError())
                .append(",\"qr_info\":").append(qrJson(b)).append(",\"data_matrix_info\":").append(dmJson(b))
                .append(",\"pdf417_info\":").append(pdfJson(b)).append(",\"aztec_info\":");
            appendAztecJson(out, b);
            out.append(",\"maxicode_info\":");
            appendMaxiCodeJson(out, b);
            out.append(",\"data_bar_info\":");
            appendDataBarJson(out, b);
            out.append(",\"dotcode_info\":");
            appendDotCodeJson(out, b);
            out.append(",\"han_xin_info\":");
            appendHanXinJson(out, b);
            out.append(",\"ean_upc_info\":").append(eanUpcJson(b, text));
            out.append(",\"itf_info\":").append(itfJson(b, text));
            out.append('}');
        }
        out.append("],\"complete\":").append(result.isComplete()).append(",\"stop_reason\":").append(quote(stop(result.getStopReason())))
            .append(",\"elapsed_ms\":").append(result.getElapsedMs()).append(",\"localization_ms\":").append(result.getLocalizationMs())
            .append(",\"execution\":").append(executionJson(result.getExecution()))
            .append(",\"outer_elapsed_ms\":").append(outer);
        if (submittedOptions.isPresent()) out.append(",\"request_options\":").append(submittedOptions.get());
        return out.append('}').toString();
    }
    /**
     * Serializes geometry-only results without fabricating decoded payloads.
     *
     * @param result independent operation snapshot
     * @param outer outer worker-call elapsed milliseconds
     * @param submittedOptions actual options for the raw reply
     * @return protocol localization response
     */
    private static String localizationJson(final LocalizationResult result, final double outer,
                                           final String submittedOptions) {
        require(Double.isFinite(result.getElapsedMs()), "non-finite timing");
        final StringBuilder out = new StringBuilder("{\"regions\":[");
        for (int i = 0; i < result.getRegions().size(); i++) {
            final Region r = result.getRegions().get(i);
            if (i != 0) out.append(',');
            out.append("{\"left\":").append(r.getLeft()).append(",\"top\":").append(r.getTop()).append(",\"right\":").append(r.getRight())
                .append(",\"bottom\":").append(r.getBottom()).append(",\"corners\":").append(cornersJson(r.getCorners())).append('}');
        }
        return out.append("],\"complete\":").append(result.isComplete()).append(",\"stop_reason\":").append(quote(stop(result.getStopReason())))
            .append(",\"execution\":").append(executionJson(result.getExecution()))
            .append(",\"elapsed_ms\":").append(result.getElapsedMs()).append(",\"outer_elapsed_ms\":").append(outer)
            .append(",\"request_options\":").append(submittedOptions).append('}').toString();
    }
    /**
     * Requires an absolute wire path without control characters.
     *
     * @param value wire field to parse
     * @return validated absolute path
     * @throws IllegalArgumentException if the path is relative or contains control characters
     */
    private static Path path(final String value) {
        if (!Paths.get(value).isAbsolute() || value.chars().anyMatch((final int c) -> c < 32 || c == 127))
            throw new IllegalArgumentException("path must be absolute without control characters");
        return Paths.get(value);
    }

    private static boolean canonicalUnsigned(final String value) {
        return !value.isEmpty() && (value.length() == 1 || value.charAt(0) != '0') && asciiDigits(value);
    }

    /**
     * Parses an unsigned decimal integer without signs or whitespace.
     *
     * @param value wire field to parse
     * @return nonnegative integer
     * @throws IllegalArgumentException if the field is not an unsigned int
     */
    private static int unsigned(final String value) {
        if (!canonicalUnsigned(value)) throw new IllegalArgumentException("invalid unsigned field");
        return Integer.parseInt(value);
    }

    private static int itfBound(final String value) {
        return value.equals("-1") ? -1 : unsigned(value);
    }
    /**
     * Parses an unsigned decimal budget without narrowing the Java long.
     *
     * @param value wire field to parse
     * @return selected millisecond budget, or empty if the protocol requests unlimited time
     * @throws IllegalArgumentException if the field is not a nonnegative Java long
     */
    private static OptionalLong budget(final String value) {
        if (!canonicalUnsigned(value)) throw new IllegalArgumentException("invalid budget");
        final long raw = Long.parseLong(value);
        return raw == 0 ? OptionalLong.empty() : OptionalLong.of(raw);
    }
    /** Resolves the explicit family mask without translating retired IDs. */
    private static Set<Symbology> symbologies(final int mask) {
        final Set<Symbology> families = EnumSet.noneOf(Symbology.class);
        for (final SymbologyOptions option : selection(mask, 15, 0, 7, 0, -1, 7, 3, 127, 1)
                .getSymbologies()) families.add(option.getSymbology());
        return families;
    }

    /** Validates every selection word, including options for disabled families. */
    private static SymbologySelection selection(final int mask, final int retailMask, final int policy,
            final int itfMask, final int min, final int max, final int qrMask, final int pdf417Mask,
            final int dataBarMask, final int readLinkedComponent) {
        return SelectionWords.fromRaw(mask, retailMask, policy, itfMask, min, max,
                qrMask, pdf417Mask, dataBarMask, readLinkedComponent);
    }
    /**
     * Converts actual enum capabilities through their explicit protocol IDs.
     *
     * @param supported actual owner capabilities
     * @return protocol capability mask
     */
    private static int supportedMask(final Set<Symbology> supported) {
        int mask=0;
        for (final Symbology symbology : supported) mask |= 1 << (symbology.getId() - 1);
        require(Integer.bitCount(mask)==supported.size(),"unrepresentable supported symbologies");
        return mask;
    }
    /**
     * Validates one wire record before invoking the selected native operation.
     *
     * @param line tab-separated protocol-11 request
     * @return processed JSON response
     * @throws Exception if record validation, input reading or native processing fails
     */
    private String request(final String line) throws Exception {
        final String[] f = line.split("\t", -1);
        if (f.length != (mode == Mode.SUPPLIED ? 17 : 16))
            throw new IllegalArgumentException("incorrect protocol11 field count");
        final int w = unsigned(f[0]);
        final int h = unsigned(f[1]);
        final int s = unsigned(f[2]);
        final int c = unsigned(f[14]);
        final OptionalLong b = budget(f[3]);
        final SymbologySelection selected = selection(unsigned(f[4]), unsigned(f[5]),
            unsigned(f[6]), unsigned(f[7]), itfBound(f[8]), itfBound(f[9]),
            unsigned(f[10]), unsigned(f[11]), unsigned(f[12]), unsigned(f[13]));
        if (w < 1 || w > 65535 || h < 1 || h > 65535 || (long)w*h > 100_000_000) throw new IllegalArgumentException("invalid image dimensions");
        if (s < w) throw new IllegalArgumentException("invalid stride");
        if (c > 128 || c < (mode == Mode.SUPPLIED ? 0 : 1)) throw new IllegalArgumentException("invalid options");
        final byte[] pixels = Files.readAllBytes(path(f[15]));
        final List<Region> regions = mode == Mode.SUPPLIED
            ? new QuadJson(new String(Files.readAllBytes(path(f[16])), StandardCharsets.UTF_8)).parse(w, h)
            : Collections.emptyList();
        if (mode == Mode.SUPPLIED && regions.size() != c) throw new IllegalArgumentException("region cap must equal supplied count");
        if (mode == Mode.LOCALIZE) {
            final LocalizationOptions options = LocalizationOptions.builder().budgetMs(b).maxRegions(c).symbologies(selected).build();
            final long start = System.nanoTime();
            final LocalizationResult r = scanner.get().findRegionsGray(pixels, w, h, s, options);
            return localizationJson(r, (System.nanoTime()-start)/1_000_000.0,
                requestOptionsJson(options.getBudgetMs(), options.getMaxRegions(), options.getSymbologies().get()));
        }
        if (mode == Mode.SUPPLIED) {
            final DecodeOptions options = DecodeOptions.builder().budgetMs(b).symbologies(selected).build();
            final long start = System.nanoTime();
            final DecodingResult r = decoder.get().decodeRegionsGray(pixels, w, h, s, regions, options);
            return decodingResponse(r, (System.nanoTime()-start)/1_000_000.0,
                options.getBudgetMs(), regions.size(), options.getSymbologies().get());
        }
        final ScanOptions options = ScanOptions.builder().budgetMs(b).maxRegions(c).symbologies(selected).build();
        final long start = System.nanoTime();
        final DecodingResult r = scanner.get().scanGray(pixels, w, h, s, options);
        return decodingResponse(r, (System.nanoTime()-start)/1_000_000.0,
            options.getBudgetMs(), options.getMaxRegions(), options.getSymbologies().get());
    }
    /** A strict parser for the deliberately restricted protocol JSON grammar. */
    private static final class QuadJson {
        private final String text; private int at;
        /**
         * Creates a parser for the deliberately restricted supplied-region grammar.
         *
         * @param text complete supplied-region JSON document
         */
        QuadJson(final String text) { this.text=text; }
        /** Consumes JSON whitespace without accepting other characters. */
        private void ws() { while (at<text.length() && " \t\r\n".indexOf(text.charAt(at))>=0) at++; }
        /**
         * Consumes an optional punctuation token after whitespace.
         *
         * @param c expected punctuation token
         * @return whether the token was consumed
         */
        private boolean take(final char c) { ws(); if (at<text.length() && text.charAt(at)==c) {at++; return true;} return false; }
        /**
         * Reports whether the next character is an ASCII decimal digit.
         *
         * @return whether a decimal digit follows
         */
        private boolean digit() { return at<text.length() && text.charAt(at)>='0' && text.charAt(at)<='9'; }
        /**
         * Rejects a failed supplied-region grammar constraint.
         *
         * @param ok required parser constraint
         * @throws IllegalArgumentException if the parser constraint fails
         */
        private void expect(final boolean ok) { if (!ok) throw new IllegalArgumentException("invalid quadrilateral JSON"); }
        /**
         * Parses one finite JSON number without accepting leading zeros.
         *
         * @return finite parsed coordinate
         * @throws IllegalArgumentException if the next value is not a finite JSON number
         */
        private double number() {
            ws(); final int first=at;
            if (at<text.length() && text.charAt(at)=='-') at++;
            if (at<text.length() && text.charAt(at)=='0') at++;
            else {final int start=at; while(digit()) at++; expect(at>start);}
            if (at<text.length() && text.charAt(at)=='.') {at++; final int start=at; while(digit()) at++; expect(at>start);}
            if (at<text.length() && (text.charAt(at)=='e' || text.charAt(at)=='E')) {
                at++; if(at<text.length() && (text.charAt(at)=='+' || text.charAt(at)=='-')) at++;
                final int start=at; while(digit()) at++; expect(at>start);
            }
            final double value=Double.parseDouble(text.substring(first,at));
            expect(Double.isFinite(value)); return value;
        }
        /**
         * Parses at most 128 convex quadrilaterals and consumes the complete document.
         *
         * @param width submitted frame width in pixels
         * @param height submitted frame height in pixels
         * @return validated supplied-region list
         * @throws IllegalArgumentException if the grammar, geometry or region count is invalid
         */
        List<Region> parse(final int width, final int height) {
            expect(take('[')); final List<Region> result=new ArrayList<>();
            if (!take(']')) {
                do {
                    expect(result.size()<128 && take('[')); final double[] q=new double[8];
                    for(int i=0;i<8;i++){if(i!=0)expect(take(','));q[i]=number();}
                    expect(take(']')); result.add(Region.fromCorners(q, width, height));
                    if(take(']')) break;
                    expect(take(','));
                } while(true);
            }
            ws(); expect(at==text.length()); return result;
        }
    }
    private static final String[] L={"0001101","0011001","0010011","0111101","0100011","0110001","0101111","0111011","0110111","0001011"};
    private static final String[] G={"0100111","0110011","0011011","0100001","0011101","0111001","0000101","0010001","0001001","0010111"};
    private static final String[] TEXT={"4006381333931","96385074","036000291452","04252614"};
    private static final EanUpcSubtype[] FIXTURE_SUBTYPES={
        EanUpcSubtype.EAN_13,EanUpcSubtype.EAN_8,EanUpcSubtype.UPC_A,EanUpcSubtype.UPC_E
    };
    /** Small independently rendered retail symbols for installed-library selftests. */
    private static final class Fixture {
        final byte[] pixels; final Region region;
        /**
         * Renders an independent retail symbol and its supplied decoding region.
         *
         * @param kind retail fixture index in {@code 0..3}
         */
        Fixture(final int kind) {
            final String digits=new String[]{TEXT[0],TEXT[1],"0036000291452","425261"}[kind];
            final String parity=new String[]{"LGLLGG","LLLL","LLLLLL","GLGGLL"}[kind];
            final StringBuilder bits=new StringBuilder("101");
            if(kind==3) {
                for(int i=0;i<6;i++) bits.append((parity.charAt(i)=='L'?L:G)[digits.charAt(i)-'0']);
                bits.append("010101");
            } else {
                final int half=kind==1?4:6;
                final int offset=kind==1?0:1;
                for(int i=0;i<half;i++)bits.append((parity.charAt(i)=='L'?L:G)[digits.charAt(i+offset)-'0']);
                bits.append("01010");
                for(int i=offset+half;i<digits.length();i++)for(final char c:L[digits.charAt(i)-'0'].toCharArray())bits.append(c=='0'?'1':'0');
                bits.append("101");
            }
            final int left=320-bits.length()*3/2;
            final int right=left+bits.length()*3;
            pixels=new byte[640*480];Arrays.fill(pixels,(byte)255);
            for(int y=180;y<300;y++)for(int i=0;i<bits.length();i++)if(bits.charAt(i)=='1')Arrays.fill(pixels,y*640+left+3*i,y*640+left+3*i+3,(byte)0);
            region=Region.fromCorners(new double[]{left,180,right,180,right,300,left,300},640,480);
        }
    }

    /** Checks exact retail digits, subtype, suffix and linear physical evidence. */
    private static boolean expectedEanUpc(final Barcode barcode, final int kind,
                                          final Optional<String> supplement) {
        if (barcode.getSymbology() != Symbology.EAN_UPC
            || !(barcode.getDetails() instanceof EanUpcDetails)) return false;
        final EanUpcDetails details = (EanUpcDetails) barcode.getDetails();
        return details.getSubtype() == FIXTURE_SUBTYPES[kind] && details.getSupplement().equals(supplement)
            && barcode.getText().equals(Optional.of(TEXT[kind] + supplement.orElse("")))
            && details.getVotes() >= 2 && details.getVotes() <= details.getScanlines()
            && details.getScanlines() <= 21;
    }

    /** Exercises both JNI decoding endpoints on independent EAN-13 plus 05 pixels. */
    private static void eanUpcSelfTest(final RegionDecoder decoder, final OptionalInt participants) {
        final Fixture fixture = new Fixture(0);
        // EAN-2 start, L0, separator, G5 (05 mod 4 = 1), at a 9X gap.
        final String bits = "10110001101010111001";
        final int left = fixture.region.getRight() + 9 * 3;
        for (int y = 198; y < 288; y++) for (int i = 0; i < bits.length(); i++)
            if (bits.charAt(i) == '1') Arrays.fill(fixture.pixels, y * 640 + left + 3 * i,
                y * 640 + left + 3 * i + 3, (byte) 0);
        try (final Scanner scanner = new Scanner(ExecutionOptions.builder().maxParticipants(participants).build())) {
            for (final SupplementPolicy policy : Arrays.asList(SupplementPolicy.REQUIRE_2, SupplementPolicy.REQUIRE_5)) {
                final SymbologySelection selection = SymbologySelection.builder().symbologies(
                    EanUpcOptions.builder().subtypes(EanUpcSubtype.EAN_13).supplement(policy).build()).build();
                final DecodingResult whole = scanner.scanGray(fixture.pixels, 640, 480, 640,
                    ScanOptions.builder().symbologies(selection).build());
                final DecodingResult supplied = decoder.decodeRegionsGray(fixture.pixels, 640, 480, 640,
                    Collections.singletonList(fixture.region), DecodeOptions.builder().symbologies(selection).build());
                final boolean expectResult = policy == SupplementPolicy.REQUIRE_2;
                for (final DecodingResult result : Arrays.asList(whole, supplied)) {
                    require(result.getBarcodes().size() == (expectResult ? 1 : 0),
                        "EAN/UPC supplement policy " + policy + " returned unexpected records");
                    // An exhaustive miss is not required: the mismatching suffix can exhaust
                    // bounded search work even though the operation has no time budget.
                    final LocalizationStop stop = result.isComplete() ? LocalizationStop.COMPLETE
                        : LocalizationStop.WORK_LIMIT;
                    require(result.getStopReason().equals(Optional.of(stop))
                        && (!expectResult || result.isComplete()), "EAN/UPC supplement stop: " + policy);
                    if (expectResult) {
                        require(expectedEanUpc(result.getBarcodes().get(0), 0, Optional.of("05"))
                            && signature(result).contains("\"ean_upc_info\":{\"subtype\":\"EAN_13\",\"supplement\":\"05\"}"),
                            "EAN/UPC exact supplemental text or metadata");
                    }
                }
            }
        }
    }
    /**
     * Copies a 640 by 480 fixture into a padded stride with minimal final-row storage.
     *
     * @param pixels tightly packed fixture samples
     * @return independently allocated padded pixels
     */
    private static byte[] padded(final byte[] pixels) {
        final byte[] result=new byte[647*479+640];Arrays.fill(result,(byte)73);
        for(int y=0;y<480;y++)System.arraycopy(pixels,y*640,result,y*647,640);
        return result;
    }
    /**
     * Normalizes timing and execution counters for independent-result parity comparisons.
     *
     * @param result independent operation snapshot
     * @return timing-independent result signature
     */
    private static String signature(final DecodingResult result) {
        return recordsJson(DecodingResult.builder(result.isComplete(),result.getStopReason(),ExecutionInfo.builder(1, 1).poolHelpers(0).participantsUsed(1).peakParticipants(1).build()).barcodes(result.getBarcodes()).build(),0,Optional.empty());
    }
    /**
     * Serializes the complete retained localization geometry for parity comparisons.
     *
     * @param result independent operation snapshot
     * @return complete geometry signature
     */
    private static String geometry(final LocalizationResult result) {
        final StringBuilder out=new StringBuilder();for(final Region r:result.getRegions())out.append(r.getLeft()).append(',').append(r.getTop()).append(',').append(r.getRight()).append(',').append(r.getBottom()).append(cornersJson(r.getCorners()));return out.toString();
    }
    /**
     * Requires a validation call to reject its input without invoking a substitute path.
     *
     * @param call validation action expected to fail
     * @throws IllegalStateException if the action accepts its input
     */
    private static void rejects(final Runnable call) {
        try {call.run();}catch(final IllegalArgumentException expected){return;}
        throw new IllegalStateException("invalid input accepted");
    }

    /** Compares packed and borrowed ROI ingress; maps fitted corners back by pixel origin. */
    private static void suppliedWindowSelfTest(final RegionDecoder decoder, final Fixture fixture,
            final Barcode parentRead) {
        final int stride = 640, originX = 81, originY = 90, width = 480, height = 300;
        final int offset = originY * stride + originX;
        final int end = offset + (height - 1) * stride + width;
        final byte[] parent = Arrays.copyOf(fixture.pixels, end);
        final byte[] packed = new byte[height * width];
        for (int row = 0; row < height; row++) {
            System.arraycopy(parent, offset + row * stride, packed, row * width, width);
        }
        final double[] corners = fixture.region.getCorners();
        for (int i = 0; i < corners.length; i += 2) {
            corners[i] -= originX;
            corners[i + 1] -= originY;
        }
        final List<Region> proposals = Arrays.asList(
                Region.fromCorners(new double[]{-3, 5, -3, 20, 20, 20, 20, 5}, width, height),
                Region.fromCorners(corners, width, height));
        final DecodeOptions options = DecodeOptions.builder()
                .symbologies(EanUpcOptions.builder().subtypes(EanUpcSubtype.EAN_13).build()).build();
        rejects(() -> decoder.decodeRegionsGray(parent, offset + 1, width, height, stride, proposals, options));
        final DecodingResult window = decoder.decodeRegionsGray(parent, offset, width, height, stride, proposals, options);
        final DecodingResult copy = decoder.decodeRegionsGray(packed, width, height, width, proposals, options);
        require(window.isComplete() && window.getLocalizationMs() == 0 && window.getBarcodes().size() == 1
                && expectedEanUpc(window.getBarcodes().get(0), 0, Optional.empty())
                && signature(window).equals(signature(copy)), "supplied ROI differs from its packed pixels");
        final double[] local = window.getBarcodes().get(0).getCorners();
        final double[] full = parentRead.getCorners();
        for (int i = 0; i < local.length; i += 2) {
            require(Math.abs(local[i] + originX - full[i]) < 1e-4
                    && Math.abs(local[i + 1] + originY - full[i + 1]) < 1e-4,
                    "map ROI corners by pixel origin, not by the byte offset");
        }
    }

    /**
     * Exercises supplied-region ownership, payload and validation contracts.
     *
     * @param participants caller-inclusive participant limit, or empty for automatic allocation
     * @throws IllegalStateException if a selftest observation violates its contract
     */
    private static void suppliedSelfTest(final OptionalInt participants) {
        final String[][] valid={
            {"CODE_39"," 00AZ-. $/+% "},{"CODE_93","\0\n\177 001"},
            {"ITF","00"},{"ITF","00123"},{"ITF","10012345000017"}
        };
        final String[][] invalid={
            {"CODE_39",""},{"CODE_39","*"},{"CODE_39","a"},{"CODE_39","A\0"},
            {"CODE_39","é"},{"CODE_93",""},{"CODE_93","\200"},
            {"ITF"," 00 "},{"ITF","0\0"},{"ITF","1001234500001A"},{"UNKNOWN","00"}
        };
        for(final String[] value:valid)require(validText(value[1],value[0]),"valid new typed text rejected");
        for(final String[] value:invalid)require(!validText(value[1],value[0]),"malformed new typed text accepted");
        require(validText(repeat("A", 64),"CODE_39") && !validText(repeat("A", 65),"CODE_39"),"Code39 text bound");
        require(validText(repeat("\0", 120),"CODE_93") && !validText(repeat("\0", 121),"CODE_93"),"Code93 counted NUL bound");
        require(validText(repeat("0", 128),"ITF") && !validText(repeat("0", 130),"ITF"),"ITF digit bound");
        require(validItfText("10012345000018", ItfSubtype.STANDARD)
            && !validItfText("10012345000017", ItfSubtype.STANDARD)
            && validItfText("10012345000017", ItfSubtype.ITF_14)
            && !validItfText("10012345000018", ItfSubtype.ITF_14)
            && validItfText("10012345000017", ItfSubtype.IATA_2_OF_5)
            && validItfText("00123", ItfSubtype.IATA_2_OF_5)
            && !validItfText("00123", ItfSubtype.STANDARD)
            && !validItfText(repeat("0", 82), ItfSubtype.IATA_2_OF_5), "ITF typed text boundary");
        require(quote("\0\n\177").equals("\"\\u0000\\u000a\\u007f\""),"Code93 JSON controls");
        final String qrText=repeat("00\0\n\r\t\u001dé😀漢字", 100);
        require(validText(qrText,"QR_CODE") && validText("","QR_CODE")
            && validText(repeat("😀", 2048),"QR_CODE") && !validText(repeat("x", 8193),"QR_CODE")
            && !validText("\ud800","QR_CODE") && !validText("\udc00","QR_CODE"),"QR strict Unicode/capacity");
        require(!validText(repeat("x", 257),"CODE_128") && !validText("","CODE_128"),"linear text bound");
        final QRDetails qrInfo = QRDetails.builder(QrSubtype.MODEL_2, 40, "H", 7)
            .correctedCodewords(12)
            .fnc1(OptionalInt.of(2)).applicationIndicator(OptionalInt.of(222))
            .sequenceIndex(OptionalInt.of(1)).sequenceCount(OptionalInt.of(2))
            .sequenceParity(OptionalInt.of(17)).build();
        final double[] quad={0,0,21,0,21,21,0,21};
        final Barcode qr=Barcode.builder(Symbology.QR_CODE,qrInfo).text(Optional.of(qrText)).bounds(0,0,21,21).corners(quad).fitError(.01).build();
        quad[0]=7;
        require(qr.getText().equals(Optional.of(qrText)) && qr.getDetails()==qrInfo && qr.getCorners()[0]==0
            && qrJson(qr).contains("\"subtype\":\"MODEL_2\"")
            && qrJson(qr).contains("\"sequence_count\":2"),"owned QR metadata/geometry");
        for(final String malformed:new String[]{"\ud800","\udc00","\ud800x","x\udc00",repeat("x", 8193)}) {
            boolean rejected=false;
            try {Barcode.builder(Symbology.QR_CODE,qrInfo).text(Optional.of(malformed)).bounds(0,0,21,21).corners(quad).fitError(.01).build();}
            catch(final IllegalStateException expected) {rejected=true;}
            require(rejected,"public QR builder accepted invalid UTF-16/capacity");
        }
        require(Barcode.builder(Symbology.QR_CODE,qrInfo).text(Optional.of(repeat("😀", 2048))).bounds(0,0,21,21).corners(quad).build()
            .getText().get().getBytes(StandardCharsets.UTF_8).length==8192,"public QR UTF8 capacity");
        require(Barcode.builder(Symbology.QR_CODE,qrInfo).bounds(0,0,21,21).corners(quad).build().getText().equals(Optional.of("")),
            "public empty QR text");
        final QRDetails boundaryInfo = QRDetails.builder(QrSubtype.MODEL_2, 40, "H", 7)
            .correctedCodewords(3706)
            .fnc1(OptionalInt.of(2)).applicationIndicator(OptionalInt.of(222))
            .sequenceIndex(OptionalInt.of(15)).sequenceCount(OptionalInt.of(16))
            .sequenceParity(OptionalInt.of(255)).build();
        require(boundaryInfo.getCorrectedCodewords()==3706 && boundaryInfo.getSequenceIndex().equals(OptionalInt.of(15))
            && boundaryInfo.getSequenceParity().equals(OptionalInt.of(255)),"public QR metadata extrema");
        try {
            QRDetails.builder(QrSubtype.MODEL_2, 0, "H", 7).build();
            throw new IllegalStateException("invalid QR metadata accepted");
        } catch (final IllegalArgumentException expected) { }
        try {
            Barcode.builder(Symbology.QR_CODE,LinearDetails.builder(2, 2).build()).text(Optional.of(qrText)).bounds(0,0,21,21).corners(quad).fitError(.01).build();
            throw new IllegalStateException("fabricated QR line evidence accepted");
        } catch (final IllegalArgumentException expected) { }
        final byte[] binary=new byte[4096];
        for(int i=0;i<binary.length;i++)binary[i]=(byte)i;
        final DataMatrixDetails dmInfo=DataMatrixDetails.builder(binary,144,144).build();
        final Barcode dm=Barcode.builder(Symbology.DATA_MATRIX,dmInfo).bounds(0,0,21,21).corners(quad).build();
        binary[0]=99;final byte[] returned=dmInfo.getPayloadBytes();returned[1]=99;
        require(dmInfo.getPayloadBytes()[0]==0 && dmInfo.getPayloadBytes()[1]==1
            && dmInfo.getPayloadBytes().length==4096 && !dmInfo.isTextAvailable() && !dm.getText().isPresent(),
            "Data Matrix arrays must be defensive and binary independent of text");
        require(dmJson(dm).contains("\"payload_bytes\":[0,1,2") && qrJson(dm).equals("null"),
            "Data Matrix JSON must preserve unsigned counted bytes");
        final DecodingResult dmResult=DecodingResult.builder(true,Optional.of(LocalizationStop.COMPLETE),ExecutionInfo.builder(1, 1).poolHelpers(0).participantsUsed(1).peakParticipants(1).build()).barcodes(Collections.singletonList(dm)).build();
        final String binaryRecord = recordsJson(dmResult, 0, Optional.empty());
        require(binaryRecord.contains("\"text\":\"\"") && binaryRecord.contains("\"has_text\":false")
                && binaryRecord.contains("\"data_bar_info\":null")
                && binaryRecord.contains("\"ean_upc_info\":null")
                && binaryRecord.contains("\"dotcode_info\":null"),
                "absent Java text and foreign details must keep their wire representations");
        try {dmResult.getBarcodes().clear();throw new IllegalStateException("mutable barcode list");}
        catch(final UnsupportedOperationException expected) { }
        final DataBarDetails dataBar = DataBarDetails.builder(DataBarDetails.Layout.EXPANDED, 1,
                DataBarDetails.Linkage.CC_B, 5).secondaryOffset(OptionalInt.of(6))
                .votes(3).scanlines(4).extraPackets(Arrays.asList(
                        DataBarDetails.Packet.builder("]e1", new byte[] {'2', '1', 'X'}).build(),
                        DataBarDetails.Packet.builder("]e2", new byte[] {0, (byte) 255, 29}).build())).build();
        final Barcode composite = Barcode.builder(Symbology.GS1_DATABAR, dataBar).corners(quad)
                .text(Optional.of("10ABC\u001d21123")).build();
        final String compositeRecord = recordsJson(DecodingResult.builder(true,
                Optional.of(LocalizationStop.COMPLETE), ExecutionInfo.builder(1, 1).poolHelpers(0).participantsUsed(1).peakParticipants(1).build())
                .barcodes(Collections.singletonList(composite)).build(), 0, Optional.empty());
        require(compositeRecord.contains("\"text\":\"10ABC\\u001d21123\"")
                && compositeRecord.contains("\"votes\":3,\"scanlines\":4")
                && compositeRecord.contains("\"data_bar_info\":{\"layout\":\"EXPANDED\","
                        + "\"data_rows\":1,\"linkage\":\"CC_B\",\"primary_length\":5,"
                        + "\"secondary_offset\":6,\"extra_packets\":["
                        + "{\"identifier\":\"]e1\",\"bytes\":[50,49,88]},"
                        + "{\"identifier\":\"]e2\",\"bytes\":[0,255,29]}]}"),
                "DataBar wire text, physical votes, offsets or extra packets changed");
        final DotCodeDetails dotcode = DotCodeDetails.builder(new byte[] {0, (byte) 255, 65, 0},
                15, 16, 3).textAvailable(false).readerProgramming(true)
                .sequenceIndex(OptionalInt.of(2)).sequenceCount(OptionalInt.of(2))
                .eciControls(new AztecDetails.EciControl[] {
                    AztecDetails.EciControl.builder(0, 899).build(), AztecDetails.EciControl.builder(4, 26).build()
                }).build();
        final Barcode dots = Barcode.builder(Symbology.DOTCODE, dotcode).corners(quad).build();
        final String dotcodeRecord = recordsJson(DecodingResult.builder(true,
                Optional.of(LocalizationStop.COMPLETE), ExecutionInfo.builder(1, 1).poolHelpers(0).participantsUsed(1).peakParticipants(1).build())
                .barcodes(Collections.singletonList(dots)).build(), 0, Optional.empty());
        require(dotcodeRecord.contains("\"text\":\"\"")
                && dotcodeRecord.contains("\"votes\":1,\"scanlines\":0")
                && dotcodeRecord.contains("\"dotcode_info\":{\"payload_bytes\":[0,255,65,0],"
                        + "\"has_text\":false,\"rows\":15,\"columns\":16,\"mask\":3,"
                        + "\"corrected_codewords\":0,\"gs1\":false,\"reader_programming\":true,"
                        + "\"macro_format\":null,\"eci_controls\":[[0,899],[4,26]],"
                        + "\"sequence_index\":2,\"sequence_count\":2}"),
                "DotCode wire bytes, text availability, matrix evidence or controls changed");
        require(dotcodeRecord.contains("\"han_xin_info\":null"), "missing inactive Han Xin arm");
        final HanXinDetails hanXin = HanXinDetails.builder(new byte[] {0, (byte) 255}, 4, 2, 1)
            .textAvailable(false).correctedCodewords(3).eciControls(new HanXinDetails.EciControl[] {
                new HanXinDetails.EciControl(2, 26), new HanXinDetails.EciControl(2, 999999)
            }).build();
        final Barcode han = Barcode.builder(Symbology.HAN_XIN, hanXin).corners(quad).build();
        final String hanRecord = recordsJson(DecodingResult.builder(true,
                Optional.of(LocalizationStop.COMPLETE),
                ExecutionInfo.builder(1, 1).participantsUsed(1).peakParticipants(1).build())
                .barcodes(Collections.singletonList(han)).build(), 0, Optional.empty());
        require(hanRecord.contains("\"han_xin_info\":{\"payload_bytes\":[0,255],"
                + "\"has_text\":false,\"version\":4,\"level\":2,\"mask\":1,"
                + "\"corrected_codewords\":3,\"gs1\":false,"
                + "\"eci_controls\":[[2,26],[2,999999]]}"),
                "Han Xin wire evidence changed");
        for(final int length:new int[]{0,4096}) {
            final DataMatrixDetails emptyOrFull=DataMatrixDetails.builder(new byte[length],10,10).textAvailable(true).eci(OptionalInt.of(26)).build();
            require(Barcode.builder(Symbology.DATA_MATRIX,emptyOrFull).bounds(0,0,21,21).corners(quad).build().getText().equals(Optional.of("")),
                "available empty Data Matrix text");
        }
        final String dmText="\0é\0";
        final DataMatrixDetails transcoded = DataMatrixDetails.builder(
            new byte[]{0, (byte) 233, 0}, 10, 10).textAvailable(true).eci(OptionalInt.of(3)).build();
        final Barcode textDm=Barcode.builder(Symbology.DATA_MATRIX,transcoded).text(Optional.of(dmText)).bounds(0,0,21,21).corners(quad).build();
        require(textDm.getText().equals(Optional.of(dmText)) && textDm.getText().get().getBytes(StandardCharsets.UTF_8).length==4
            && ((DataMatrixDetails) textDm.getDetails()).getPayloadBytes().length==3
            && Arrays.equals(((DataMatrixDetails) textDm.getDetails()).getPayloadBytes(),new byte[]{0,(byte)233,0})
            && recordsJson(DecodingResult.builder(true,Optional.of(LocalizationStop.COMPLETE),ExecutionInfo.builder(1, 1).poolHelpers(0).participantsUsed(1).peakParticipants(1).build()).barcodes(Collections.singletonList(textDm)).build(),0,Optional.empty())
                .contains("\\u0000é\\u0000"),"counted Data Matrix ECI text/raw distinction");
        try {
            DataMatrixDetails.builder(new byte[4097],10,10).build();
            throw new IllegalStateException("overcapacity Data Matrix payload accepted");
        } catch(final IllegalArgumentException expected) { }
        Optional<DecodingResult> owned=Optional.empty();
        Optional<String> retained=Optional.empty();
        try(final RegionDecoder decoder=new RegionDecoder(ExecutionOptions.builder().maxParticipants(participants).build())) {
            final Fixture selectedFixture=new Fixture(0);
            final DecodingResult none=decoder.decodeRegionsGray(selectedFixture.pixels,640,480,640,
                Collections.singletonList(selectedFixture.region),DecodeOptions.builder().budgetMs(1001).symbologies(SymbologySelection.defaults()).build());
            require(none.isComplete() && none.getBarcodes().isEmpty() && none.getLocalizationMs()==0,"supplied empty-set no-search");
            rejects(()->DecodeOptions.builder().budgetMs(-1).build());
            final DecodingResult selected=decoder.decodeRegionsGray(selectedFixture.pixels,640,480,640,
                Collections.singletonList(selectedFixture.region),DecodeOptions.builder().budgetMs(1001).symbologies(selection(0x20000, 1, 0, 7, 0, -1, 7, 3, 127, 1)).build());
            require(selected.isComplete() && selected.getBarcodes().size()==1
                && expectedEanUpc(selected.getBarcodes().get(0), 0, Optional.empty()),
                "supplied finite >1000 budget/selection/reuse");
            suppliedWindowSelfTest(decoder, selectedFixture, selected.getBarcodes().get(0));
            for(int kind=0;kind<4;kind++) {
                final Fixture f=new Fixture(kind);final byte[] original=f.pixels.clone();
                final DecodingResult r=decoder.decodeRegionsGray(f.pixels,640,480,640,Collections.singletonList(f.region));
                require(r.getBarcodes().size()==1 && expectedEanUpc(r.getBarcodes().get(0),kind,Optional.empty())
                    && r.getLocalizationMs()==0 && r.isComplete()
                    && r.getStopReason().equals(Optional.of(LocalizationStop.COMPLETE)),"unlimited four-subtype supplied acceptance");
                final String snapshot=signature(r);
                // Padding invariance compares equal unlimited options, not finite-deadline progress.
                require(snapshot.equals(signature(decoder.decodeRegionsGray(padded(f.pixels),640,480,647,Collections.singletonList(f.region)))),"padding changes supplied results");
                final DecodingResult empty=decoder.decodeRegionsGray(new byte[]{-1},1,1,1,Collections.emptyList());
                require(empty.isComplete() && empty.getBarcodes().isEmpty() && empty.getLocalizationMs()==0,"empty supplied decode");
                require(Arrays.equals(original,f.pixels) && snapshot.equals(signature(r)),"input or owned results mutated");
                final double[] q=r.getBarcodes().get(0).getCorners();q[0]=999;
                require(snapshot.equals(signature(r)),"corner getter exposes output storage");
                try {r.getBarcodes().clear();throw new IllegalStateException("mutable results");}catch(final UnsupportedOperationException expected) { }
                owned=Optional.of(r);retained=Optional.of(snapshot);
            }
            eanUpcSelfTest(decoder, participants);
            // Independent StartA,NUL,newline,CodeB,FNC4,'a',checksum1,stop.
            final String widths="2114121114221422111141311141311211242221222331112";
            final byte[] pixels=new byte[640*480];Arrays.fill(pixels,(byte)255);
            int x=185;
            for(int i=0;i<widths.length();i++) {
                final int end=x+(widths.charAt(i)-'0')*3;
                if(i%2==0)for(int y=180;y<300;y++)Arrays.fill(pixels,y*640+x,y*640+end,(byte)0);
                x=end;
            }
            final Region unicodeRegion=Region.fromCorners(new double[]{185,220,455,220,455,260,185,260},640,480);
            final DecodingResult unicode=decoder.decodeRegionsGray(pixels,640,480,640,Collections.singletonList(unicodeRegion));
            require(unicode.getBarcodes().size()==1 && unicode.getBarcodes().get(0).getSymbology() == Symbology.CODE_128
                && unicode.getBarcodes().get(0).getText().equals(Optional.of("\0\ná")),"Code128 counted Unicode decode");
            require(recordsJson(unicode,0,Optional.empty()).contains("\\u0000\\u000aá"),"Code128 JSON escaping");
            decoder.decodeRegionsGray(new byte[]{-1},1,1,1,Collections.emptyList());
            require(unicode.getBarcodes().get(0).getText().equals(Optional.of("\0\ná")),"Code128 owned Unicode snapshot");
            rejects(()->decoder.decodeRegionsGray(new byte[]{-1},1,1,1,Collections.singletonList(new Region(0,0,1,1,new double[8])),DecodeOptions.builder().budgetMs(1).build()));
            decoder.close();decoder.close();
            try {decoder.decodeRegionsGray(new byte[]{-1},1,1,1,Collections.emptyList());throw new IllegalStateException("closed decoder accepted call");}
            catch(final IllegalStateException expected){require("region decoder is closed".equals(expected.getMessage()),"closed decoder contract");}
        }
        require(retained.get().equals(signature(owned.get())),"owned result lifetime");
    }
    /**
     * Exercises the installed scanner, including padding and deadline semantics.
     *
     * @param localize whether to exercise geometry-only rather than combined scanning
     * @param participants caller-inclusive participant limit, or empty for automatic allocation
     * @throws IllegalStateException if a selftest observation violates its contract
     */
    private static void selfTest(final boolean localize, final OptionalInt participants) {
        for(final String json:Arrays.asList("[true]", "[[0,0,1,1,1,0,0,1]]", "[[0,0,0,0,0,0,0,0]]",
                "[[0,0,1,0,1,1,0,1,2]]","[[00,0,1,0,1,1,0,1]]","[]x","[[],]"))
            rejects(()->new QuadJson(json).parse(5, 4));
        final Region parsed = new QuadJson("[[-2,1,-2,7,6,7,6,1]]").parse(5, 4).get(0);
        require(parsed.getLeft() == 0 && parsed.getTop() == 1 && parsed.getRight() == 5 && parsed.getBottom() == 4
                && Arrays.equals(parsed.getCorners(), new double[]{-2,1,6,1,6,7,-2,7}),
                "quad parser must retain external corners and clip bounds to the submitted frame");
        rejects(()->path("relative.gray"));rejects(()->path("/tmp/a\r.gray"));
        require(!ScanOptions.defaults().getBudgetMs().isPresent() && ScanOptions.defaults().getMaxRegions()==32
            && !LocalizationOptions.defaults().getBudgetMs().isPresent() && LocalizationOptions.defaults().getMaxRegions()==32,"defaults changed");
        final Fixture f=new Fixture(0);final byte[] original=f.pixels.clone();
        try(final BarryConsumer owner = new BarryConsumer(localize ? Mode.LOCALIZE : Mode.SCAN, participants)) {
            for (final String[] sample : new String[][] {
                    {"1\t1\t1\t0\t0\t15\t0\t7\t0\t-1\t32\tnot-a-path",
                        "incorrect protocol11 field count"},
                    {"1\t1\t1\t0\t0\t15\t0\t7\t0\t-1\t7\t3\t127\t32\tnot-a-path",
                        "incorrect protocol11 field count"},
                    {"1\t1\t1\t0\t0\t15\t0\t8\t0\t-1\t7\t3\t127\t1\t32\tnot-a-path",
                        "unknown ITF subtype bits"},
                    {"1\t1\t1\t0\t0\t15\t0\t7\t5\t4\t7\t3\t127\t1\t32\tnot-a-path", "ITF bounds"},
                    {"1\t1\t1\t0\t0\t15\t0\t7\t-1\t-1\t7\t3\t127\t1\t32\tnot-a-path", "ITF bounds"},
                    {"1\t1\t1\t0\t0\t15\t0\t7\t0\t-2\t7\t3\t127\t1\t32\tnot-a-path",
                        "invalid unsigned field"},
                    {"1\t1\t1\t0\t0\t15\t0\t7\t0\t-0\t7\t3\t127\t1\t32\tnot-a-path",
                        "invalid unsigned field"},
                    {"1\t1\t1\t0\t0\t15\t0\t7\t00\t-1\t7\t3\t127\t1\t32\tnot-a-path",
                        "invalid unsigned field"},
                    {"1\t1\t1\t0\t0\t15\t0\t7\t0\t-1\t8\t3\t127\t1\t32\tnot-a-path",
                        "unknown QR subtype bits"},
                    {"1\t1\t1\t0\t0\t15\t0\t7\t0\t-1\t7\t4\t127\t1\t32\tnot-a-path",
                        "unknown PDF417 subtype bits"},
                    {"1\t1\t1\t0\t0\t15\t0\t7\t0\t-1\t7\t3\t128\t1\t32\tnot-a-path",
                        "unknown DataBar subtype bits"},
                    {"1\t1\t1\t0\t0\t15\t0\t7\t0\t-1\t7\t3\t127\t2\t32\tnot-a-path",
                        "DataBar linked-component read flag"},
                    {"1\t1\t1\t0\t0\t15\t0\t7\t0\t-1\t7\t3\t127\t-1\t32\tnot-a-path",
                        "invalid unsigned field"},
                }) {
                try {
                    owner.request(sample[0]);
                    throw new IllegalStateException("malformed raw row accepted");
                } catch (final IllegalArgumentException expected) {
                    require(expected.getMessage().startsWith(sample[1]), "malformed raw row reached image work");
                } catch (final Exception unexpected) {
                    throw new IllegalStateException("malformed raw row reached image work", unexpected);
                }
            }
            final Scanner scanner = owner.scanner.get();
            rejects(()->scanner.scanGray(new byte[0],0,1,1));
            rejects(()->scanner.scanGray(f.pixels,640,480,639));
            rejects(()->scanner.scanGray(new byte[0],1,1,1));
            rejects(()->ScanOptions.builder().budgetMs(-1).build());
            rejects(()->DecodeOptions.builder().budgetMs(-1).build());
            rejects(()->LocalizationOptions.builder().budgetMs(50).maxRegions(0).build());
            require(ScanOptions.builder().budgetMs(Long.MAX_VALUE).build().getBudgetMs().equals(OptionalLong.of(Long.MAX_VALUE)),"long budget narrowed");
            require(!budget("0").isPresent() && budget("1001").equals(OptionalLong.of(1001))
                && budget(Long.toString(Long.MAX_VALUE)).equals(OptionalLong.of(Long.MAX_VALUE)),"protocol budget narrowed");
            rejects(()->budget("9223372036854775808"));
            require(symbologies(0).isEmpty() && symbologies(NATIVE_MASK).equals(EnumSet.allOf(Symbology.class))
                && symbologies(0xee70).equals(EnumSet.complementOf(EnumSet.of(
                    Symbology.DOTCODE, Symbology.EAN_UPC, Symbology.ITF, Symbology.HAN_XIN)))
                && symbologies(0x10000).equals(Collections.singleton(Symbology.DOTCODE))
                && symbologies(0x18000).equals(EnumSet.of(Symbology.GS1_DATABAR, Symbology.DOTCODE))
                && symbologies(0x6e70).equals(EnumSet.complementOf(
                    EnumSet.of(Symbology.GS1_DATABAR, Symbology.DOTCODE, Symbology.EAN_UPC,
                        Symbology.ITF, Symbology.HAN_XIN)))
                && symbologies(0x8000).equals(Collections.singleton(Symbology.GS1_DATABAR))
                && symbologies(0x2e70).equals(EnumSet.complementOf(EnumSet.of(
                    Symbology.MAXICODE, Symbology.GS1_DATABAR, Symbology.DOTCODE, Symbology.EAN_UPC,
                    Symbology.ITF, Symbology.HAN_XIN)))
                && symbologies(0x4000).equals(Collections.singleton(Symbology.MAXICODE))
                && !symbologies(0xe70).contains(Symbology.AZTEC)
                && symbologies(0x2000).equals(Collections.singleton(Symbology.AZTEC))
                && symbologies(0x20000).equals(Collections.singleton(Symbology.EAN_UPC))
                && symbologies(0x40000).equals(Collections.singleton(Symbology.ITF))
                && symbologies(0x80000).equals(Collections.singleton(Symbology.HAN_XIN))
                && symbologies(512).equals(Collections.singleton(Symbology.QR_CODE)),"explicit protocol mask conversion");
            for (final int retiredOrUnknown : new int[]{1, 0x80, 0x100, 0x1000, 0x3fff0, 0x100000})
                rejects(() -> symbologies(retiredOrUnknown));
            rejects(() -> selection(0, 0x10, 0, 7, 0, -1, 7, 3, 127, 1));
            rejects(() -> selection(0, 0xf, 5, 7, 0, -1, 7, 3, 127, 1));
            rejects(() -> selection(0, 0xf, 0, 8, 0, -1, 7, 3, 127, 1));
            rejects(() -> selection(0, 0xf, 0, 7, 5, 4, 7, 3, 127, 1));
            rejects(() -> selection(0, 0xf, 0, 7, -1, -1, 7, 3, 127, 1));
            rejects(() -> selection(0, 0xf, 0, 7, 0, -2, 7, 3, 127, 1));
            rejects(() -> selection(0, 0xf, 0, 7, 0, -1, 8, 3, 127, 1));
            rejects(() -> selection(0, 0xf, 0, 7, 0, -1, 7, 4, 127, 1));
            rejects(() -> selection(0, 0xf, 0, 7, 0, -1, 7, 3, 128, 1));
            rejects(() -> selection(0, 0xf, 0, 7, 0, -1, 7, 3, 127, 2));
            final SymbologySelection dormant = selection(0, 0xf, 0, 7, 0, -1, 4, 2, 0x42, 0);
            final SelectionWords dormantWords = SelectionWords.wordsOf(dormant);
            require(dormant.getSymbologies().isEmpty() && dormantWords.enabledMask == 0
                && dormantWords.eanUpcSubtypes == 15 && dormantWords.supplementPolicy == 0
                && dormantWords.itfSubtypes == 7 && dormantWords.itfMinLength == 0
                && dormantWords.itfMaxLength == -1 && dormantWords.qrSubtypes == 4
                && dormantWords.pdf417Subtypes == 2 && dormantWords.dataBarSubtypes == 66
                && dormantWords.dataBarReadLinkedComponent == 0,
                "raw child options must retain exact values with disabled parents");
            try {
                final Path image = Files.createTempFile("barry-dormant-", ".gray");
                try {
                    Files.write(image, new byte[]{-1});
                    final String reply = owner.request("1\t1\t1\t0\t0\t15\t0\t7\t0\t-1\t4\t2\t66\t0\t32\t" + image);
                    require(reply.contains(requestOptionsJson(OptionalLong.empty(), 32, dormant))
                        && reply.contains(localize ? "\"regions\":[]" : "\"barcodes\":[]"),
                        "dormant request echo or no-search result changed");
                } finally {
                    Files.delete(image);
                }
            } catch (final Exception failure) {
                throw new IllegalStateException("dormant raw request failed", failure);
            }
            final SymbologySelection none = selection(0, 0, 0, 0, 0, 0, 0, 0, 0, 1);
            final ScanOptions noFormats = ScanOptions.builder().budgetMs(1001).symbologies(none).build();
            final DecodingResult disabled=scanner.scanGray(f.pixels,640,480,640,noFormats);
            require(disabled.isComplete() && disabled.getBarcodes().isEmpty(),"empty set must do no search");
            final DecodingResult d=scanner.scanGray(f.pixels,640,480,640,ScanOptions.builder().budgetMs(1).build());
            require(!d.isComplete() && d.getStopReason().equals(Optional.of(LocalizationStop.DEADLINE)) && d.getBarcodes().isEmpty(),"scan deadline contract");
            final byte[] blank=new byte[35];Arrays.fill(blank,(byte)255);
            final DecodingResult empty=scanner.scanGray(blank,7,5,7);
            require(empty.getBarcodes().isEmpty() && empty.isComplete() && empty.getStopReason().equals(Optional.of(LocalizationStop.COMPLETE)),"unlimited blank scan retained output or timed out");
            if(localize) {
                final LocalizationOptions options=LocalizationOptions.defaults();
                final LocalizationResult r=scanner.findRegionsGray(f.pixels,640,480,640,options);
                require(!r.getRegions().isEmpty() && r.isComplete() && r.getStopReason().equals(Optional.of(LocalizationStop.COMPLETE)),"unlimited rendered body was not localized");final String snapshot=geometry(r);
                require(snapshot.equals(geometry(scanner.findRegionsGray(padded(f.pixels),640,480,647,options))),"padding changes localization geometry");
                final LocalizationResult deadline=scanner.findRegionsGray(f.pixels,640,480,640,LocalizationOptions.builder().budgetMs(1).build());
                require(!deadline.isComplete() && deadline.getStopReason().equals(Optional.of(LocalizationStop.DEADLINE)) && deadline.getRegions().isEmpty(),"localization deadline contract");
                require(scanner.findRegionsGray(blank,7,5,7).getRegions().isEmpty(),"default localization retained stale regions");
                scanner.close();require(snapshot.equals(geometry(r)),"owned region lifetime");
            } else {
                final DecodingResult r=scanner.scanGray(f.pixels,640,480,640);
                require(r.isComplete() && r.getStopReason().equals(Optional.of(LocalizationStop.COMPLETE))
                    && r.getBarcodes().stream().anyMatch((final Barcode b)->expectedEanUpc(b,0,Optional.empty())),
                    "unlimited rendered EAN-13 scan did not decode");
                final String snapshot=signature(r);scanner.close();require(snapshot.equals(signature(r)),"owned barcode lifetime");
                suppliedSelfTest(participants);
            }
            scanner.close();scanner.close();
            try {scanner.scanGray(f.pixels,640,480,640);throw new IllegalStateException("closed scanner accepted call");}
            catch(final IllegalStateException expected){require("scanner is closed".equals(expected.getMessage()),"closed scanner contract");}
        }
        require(Arrays.equals(f.pixels,original),"input mutated");
    }
    /**
     * Runs scan mode by default, a selected localization/supplied-region mode,
     * or an installed-library selftest. Optional readiness/closure records delimit
     * the lifetime of the reusable native owner; request failures remain JSON.
     *
     * @param flags operation flags, optional {@code --ready}, and optional
     * {@code --participants N} execution limit
     */
    public static void main(final String[] flags) {
        try {
            boolean ready=false;
            boolean participantsSeen=false;
            OptionalInt participants=OptionalInt.empty();
            final java.util.ArrayList<String> operationArgs=new java.util.ArrayList<>();
            for(int i=0;i<flags.length;i++) {
                final String arg=flags[i];
                if(arg.equals("--ready")) {
                    if(ready)throw new IllegalArgumentException("--ready may be specified once");
                    ready=true;
                } else if(arg.equals("--participants")) {
                    if(participantsSeen || ++i==flags.length)throw new IllegalArgumentException("--participants requires one nonnegative integer");
                    participantsSeen=true;
                    final int requested=unsigned(flags[i]);
                    if(requested!=0)participants=OptionalInt.of(requested);
                } else operationArgs.add(arg);
            }
            final String[] args=operationArgs.toArray(new String[operationArgs.size()]);
            if(args.length==1 && (args[0].equals("--self-test") || args[0].equals("--self-test-localization") || args[0].equals("--self-test-decode-regions"))) {
                if(ready)throw new IllegalArgumentException("--ready is not a selftest operation");
                if(args[0].equals("--self-test-decode-regions"))suppliedSelfTest(participants);
                else selfTest(args[0].equals("--self-test-localization"),participants);
                System.out.println("{\""+args[0].substring(2).replace('-','_')+"\":true}");return;
            }
            final Mode mode;
            if(args.length==0)mode=Mode.SCAN;
            else if(args.length==1 && args[0].equals("--localize"))mode=Mode.LOCALIZE;
            else if(args.length==1 && args[0].equals("--decode-regions"))mode=Mode.SUPPLIED;
            else throw new IllegalArgumentException("usage: BarryConsumer [--ready] [--participants N] [--localize|--decode-regions] or --self-test|--self-test-localization|--self-test-decode-regions");
            try(final BarryConsumer consumer=new BarryConsumer(mode,participants)) {
                final int supported=supportedMask(mode==Mode.SUPPLIED
                    ? consumer.decoder.get().getSupportedSymbologies()
                    : consumer.scanner.get().getSupportedSymbologies());
                final int abi = NativeBridge.abiVersion();
                final int jni = NativeBridge.bridgeVersion();
                final int options = NativeBridge.optionsContractVersion();
                require(abi == 16 && jni == 12 && options == OPTIONS_CONTRACT_VERSION && supported == NATIVE_MASK
                    && supported == NativeBridge.supportedSymbologyMask(), "raw Java product mismatch");
                if(ready) {
                    final String operation=mode==Mode.SCAN?"scan":mode==Mode.LOCALIZE?"find_regions":"decode_regions";
                    System.out.println("{\"ready\":true,\"operation\":\""+operation
                        +"\",\"protocol_version\":"+RAW_PROTOCOL_VERSION+",\"options_contract\":"+options
                        +",\"abi_version\":"+abi+",\"bridge_version\":"+jni+",\"supported_symbologies\":"+supported+",\"execution\":"
                        +executionJson(mode==Mode.SUPPLIED ? consumer.decoder.get().getExecutionInfo()
                            : consumer.scanner.get().getExecutionInfo())+"}");
                    System.out.flush();
                }
                final BufferedReader input=new BufferedReader(new InputStreamReader(System.in,StandardCharsets.UTF_8));
                // readLine strips CR, so retain all protocol characters except the framing LF.
                final StringBuilder line=new StringBuilder();
                int ch;
                while((ch=input.read())!=-1) {
                    if(ch!='\n'){line.append((char)ch);continue;}
                    try{System.out.println(consumer.request(line.toString()));}catch(final Exception e){System.out.println("{\"error\":"+quote(e.toString())+"}");}
                    System.out.flush();line.setLength(0);
                }
                if(line.length()!=0){try{System.out.println(consumer.request(line.toString()));}catch(final Exception e){System.out.println("{\"error\":"+quote(e.toString())+"}");}}
            }
            if(ready) {
                System.out.println("{\"closed\":true}");
                System.out.flush();
            }
        } catch(final Exception e) {System.out.println("{\"error\":"+quote(e.toString())+"}");System.exit(1);}
    }
}
