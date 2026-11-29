// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.examples;

import de.firehead.barry.Scanner;
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.input.symbologies.DataBarOptions;
import de.firehead.barry.input.symbologies.EanUpcOptions;
import de.firehead.barry.input.symbologies.EanUpcOptions.SupplementPolicy;
import de.firehead.barry.input.symbologies.ItfOptions;
import de.firehead.barry.input.symbologies.Pdf417Options;
import de.firehead.barry.input.symbologies.QrOptions;
import de.firehead.barry.input.symbologies.SubtypeSelection;
import de.firehead.barry.input.symbologies.SymbologyOptions;
import de.firehead.barry.output.DecodingResult;
import de.firehead.barry.symbologies.DataBarSubtype;
import de.firehead.barry.symbologies.EanUpcSubtype;
import de.firehead.barry.symbologies.ItfSubtype;
import de.firehead.barry.symbologies.Pdf417Subtype;
import de.firehead.barry.symbologies.QrSubtype;
import de.firehead.barry.symbologies.Symbology;
import java.io.File;
import java.io.IOException;
import java.util.EnumMap;
import java.util.EnumSet;
import java.util.Optional;
import java.util.OptionalInt;
import java.util.Set;

/** Minimal one-image consumer of the installed public Barry runtime. */
public final class ScanImage {
    private ScanImage() { }

    /**
     * Normalizes one PNG/JPEG, performs one ordinary full scan and prints every returned record.
     *
     * <p>The default scanner uses automatic participants, all supported formats, unlimited time
     * and a 32-record limit. Complete and partial results, including zero records, exit 0.
     * Argument errors exit 2; image, codec, runtime and native-loading failures exit 1.
     *
     * @param args image, optional family or {@code ALL}, then family-specific options;
     *     retail takes subtypes and supplement policy, ITF takes subtypes and digit bounds,
     *     QR Code and PDF417 take subtype lists, and GS1 DataBar takes a subtype list and
     *     optional linked-component flag (exactly {@code true} or {@code false})
     */
    public static void main(final String[] args) {
        if (args.length < 1 || args.length > 5) {
            System.err.println("Usage: java -jar barry-examples-<version>.jar IMAGE [FAMILY|ALL]\n"
                    + "   or: IMAGE EAN_UPC|ALL [RETAIL_SUBTYPES [SUPPLEMENT_POLICY]]\n"
                    + "   or: IMAGE ITF [ITF_SUBTYPES [MIN_DIGITS [MAX_DIGITS]]]\n"
                    + "   or: IMAGE QR_CODE|PDF417 [SUBTYPES]\n"
                    + "   or: IMAGE GS1_DATABAR [SUBTYPES [READ_LINKED_COMPONENT]]\n"
                    + "Subtype lists use comma-separated enum names, ALL, or NONE.");
            System.exit(2);
            return;
        }
        final boolean all = args.length > 1 && args[1].equals("ALL");
        final Optional<SymbologyOptions> requested;
        try {
            requested = args.length == 1 || (all && args.length == 2) ? Optional.empty()
                    : Optional.of(familyOptions(all ? Symbology.EAN_UPC : Symbology.valueOf(args[1]), args));
        } catch (final IllegalArgumentException failure) {
            System.err.println("Invalid format selection: " + failure.getMessage());
            System.exit(2);
            return;
        }
        try {
            final ImageInput.Frame image = ImageInput.load(new File(args[0]));
            try (final Scanner scanner = new Scanner()) {
                final ScanOptions options = all ? allOptions(scanner.getSupportedSymbologies(), requested)
                        : requested.isPresent() ? ScanOptions.builder().symbologies(requested.get()).build()
                        : ScanOptions.defaults();
                final DecodingResult result = scanner.scanGray(image.getPixels(), image.getWidth(),
                    image.getHeight(), image.getWidth(), options);
                System.out.print(ResultPresentation.format(image.getWidth(), image.getHeight(), result));
            }
        } catch (final IOException failure) {
            fail("Cannot read " + args[0] + ". Choose a readable PNG or JPEG.", failure);
        } catch (final IllegalArgumentException failure) {
            fail("Invalid input. Correct the image or options; an argument rejection does not invalidate the scanner.", failure);
        } catch (final IllegalStateException failure) {
            fail("Scanner closed or failed. Discard this operation and retire the owner.", failure);
        } catch (final UnsatisfiedLinkError failure) {
            fail("Cannot load Barry. Check the cause and installed JAR for this process, repair deployment and restart.", failure);
        } catch (final LinkageError failure) {
            fail("Incompatible runtime. Install matching Java classes and native library, then restart.", failure);
        }
    }

    private static void fail(final String action, final Throwable failure) {
        System.err.println(action);
        failure.printStackTrace(System.err);
        System.exit(1);
    }

    static ScanOptions allOptions(final Set<Symbology> supported,
            final Optional<SymbologyOptions> requested) {
        final EnumMap<Symbology, SymbologyOptions> enabled = new EnumMap<>(Symbology.class);
        for (final Symbology family : supported) {
            enabled.put(family, SymbologyOptions.defaultsFor(family));
        }
        requested.ifPresent((final SymbologyOptions override) ->
                enabled.replace(override.getSymbology(), override));
        return ScanOptions.builder()
                .symbologies(enabled.values().toArray(new SymbologyOptions[enabled.size()])).build();
    }

    static SymbologyOptions familyOptions(final Symbology family, final String[] args) {
        if (args.length == 2) return SymbologyOptions.defaultsFor(family);
        if (family == Symbology.GS1_DATABAR) {
            if (args.length > 4)
                throw new IllegalArgumentException("GS1_DATABAR takes a subtype list and a linked-component flag");
        } else if (family != Symbology.ITF) {
            if (family == Symbology.QR_CODE || family == Symbology.PDF417) {
                if (args.length > 3)
                    throw new IllegalArgumentException(args[1] + " takes only a subtype list");
            } else {
                if (args.length > 4)
                    throw new IllegalArgumentException("digit bounds require ITF");
                if (family != Symbology.EAN_UPC) {
                    // Preserve parsing of legacy extra arguments without enabling retail.
                    supplementPolicy(args);
                    parseSubtypes(EanUpcSubtype.class, args);
                }
            }
        }
        switch (family) {
            case EAN_UPC:
                return EanUpcOptions.builder().supplement(supplementPolicy(args))
                        .subtypes(subtypes(EanUpcSubtype.class, args)).build();
            case ITF:
                return ItfOptions.builder().subtypes(subtypes(ItfSubtype.class, args))
                        .minLength(bound(args, 3)).maxLength(bound(args, 4)).build();
            case QR_CODE:
                return QrOptions.builder().subtypes(subtypes(QrSubtype.class, args)).build();
            case PDF417:
                return Pdf417Options.builder().subtypes(subtypes(Pdf417Subtype.class, args)).build();
            case GS1_DATABAR:
                return DataBarOptions.builder().subtypes(subtypes(DataBarSubtype.class, args))
                        .readLinkedComponent(readLinkedComponent(args)).build();
            default:
                return SymbologyOptions.defaultsFor(family);
        }
    }

    private static SupplementPolicy supplementPolicy(final String[] args) {
        return args.length == 4 ? SupplementPolicy.valueOf(args[3]) : SupplementPolicy.IGNORE;
    }

    private static boolean readLinkedComponent(final String[] args) {
        if (args.length < 4 || args[3].equals("true")) return true;
        if (args[3].equals("false")) return false;
        throw new IllegalArgumentException("READ_LINKED_COMPONENT must be true or false");
    }

    private static <T extends Enum<T>> SubtypeSelection<T> subtypes(final Class<T> type,
            final String[] args) {
        return SubtypeSelection.<T>builder().subtypes(parseSubtypes(type, args)).build();
    }

    private static <T extends Enum<T>> EnumSet<T> parseSubtypes(final Class<T> type,
            final String[] args) {
        if (args[2].equals("ALL")) return EnumSet.allOf(type);
        final EnumSet<T> subtypes = EnumSet.noneOf(type);
        if (!args[2].equals("NONE")) {
            for (final String subtype : args[2].split(",", -1))
                subtypes.add(Enum.valueOf(type, subtype));
        }
        return subtypes;
    }

    private static OptionalInt bound(final String[] args, final int index) {
        if (index >= args.length || args[index].isEmpty()) return OptionalInt.empty();
        final String text = args[index];
        for (int i = 0; i < text.length(); i++) {
            final char digit = text.charAt(i);
            if (digit < '0' || digit > '9')
                throw new IllegalArgumentException("ITF digit bounds must be nonnegative integers");
        }
        return OptionalInt.of(Integer.parseInt(text));
    }
}
