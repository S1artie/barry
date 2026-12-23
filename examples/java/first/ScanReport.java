// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
package example;

import de.firehead.barry.output.Barcode;
import de.firehead.barry.output.DataBarDetails;
import de.firehead.barry.output.DecodingResult;
import de.firehead.barry.output.ExactPayloadDetails;
import de.firehead.barry.symbologies.Symbology;
import java.util.Arrays;
import java.util.Optional;

/** Keeps presentation separate from the known-answer check. */
final class ScanReport {
    private static final String HEX = "0123456789abcdef";

    private ScanReport() { }

    /**
     * Formats the short fixture report.
     * @param result completed call, possibly with an early stop
     * @return committed reads and completion status
     */
    static String describe(final DecodingResult result) {
        return describe(result, false);
    }

    /**
     * Formats a user frame without relying on fixture content or dimensions.
     * @param result completed call, possibly with an early stop
     * @return escaped text, exact payloads where available, geometry and completion status
     */
    static String describeFrame(final DecodingResult result) {
        return describe(result, true);
    }

    private static String describe(final DecodingResult result, final boolean detailed) {
        final StringBuilder output = new StringBuilder();
        for (final Barcode read : result.getBarcodes()) {
            output.append(read.getSymbology().name()).append(": ");
            final Optional<String> text = read.getText();
            if (detailed && text.isPresent()) {
                quote(output, text.get());
            } else {
                output.append(text.orElse("<unavailable>"));
            }
            output.append('\n');
            if (read.getDetails() instanceof ExactPayloadDetails) {
                payload(output, ((ExactPayloadDetails) read.getDetails()).getPayloadBytes());
            } else if (read.getDetails() instanceof DataBarDetails) {
                for (final DataBarDetails.Packet packet : ((DataBarDetails) read.getDetails()).getExtraPackets()) {
                    output.append(packet.getIdentifier()).append(' ');
                    payload(output, packet.getBytes());
                }
            }
            if (detailed) {
                output.append("bounds=[").append(read.getLeft()).append(", ").append(read.getTop())
                        .append(", ").append(read.getRight()).append(", ").append(read.getBottom())
                        .append("] corners=").append(Arrays.toString(read.getCorners())).append('\n');
            }
        }
        if (result.getBarcodes().isEmpty()) {
            output.append(result.isComplete() ? "No read this run\n" : "No read before stop\n");
        }
        return output.append(result.isComplete() ? "Complete: " : "Partial: ")
                .append(result.getStopReason().map(reason -> reason.name()).orElse("unspecified")).toString();
    }

    private static void payload(final StringBuilder output, final byte[] bytes) {
        output.append(bytes.length).append(" bytes:");
        for (final byte b : bytes) {
            output.append(' ').append(HEX.charAt((b & 255) >>> 4)).append(HEX.charAt(b & 15));
        }
        output.append('\n');
    }

    private static void quote(final StringBuilder output, final String text) {
        output.append('"');
        for (int i = 0; i < text.length(); i++) {
            final char c = text.charAt(i);
            if (c == '"' || c == '\\') {
                output.append('\\').append(c);
            } else if (c < 32 || c > 126) {
                output.append("\\u");
                for (int shift = 12; shift >= 0; shift -= 4) {
                    output.append(HEX.charAt((c >>> shift) & 15));
                }
            } else {
                output.append(c);
            }
        }
        output.append('"');
    }

    /**
     * Checks only the supplied known-answer image.
     * @param result fixture scan
     * @return whether the single expected Code 39 read was present
     */
    static boolean matchesFixture(final DecodingResult result) {
        if (result.getBarcodes().size() != 1) return false;
        final Barcode read = result.getBarcodes().get(0);
        return read.getSymbology() == Symbology.CODE_39 && read.getText().filter("BARRY"::equals).isPresent();
    }
}
