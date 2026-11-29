// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry;

import de.firehead.barry.symbologies.EanUpcSubtype;
import de.firehead.barry.symbologies.ItfSubtype;
import de.firehead.barry.symbologies.QrSubtype;
import de.firehead.barry.symbologies.Symbology;
import static org.junit.Assert.*;

import de.firehead.barry.input.DecodeOptions;
import de.firehead.barry.input.LocalizationOptions;
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.input.SymbologySelection;
import de.firehead.barry.input.symbologies.*;
import de.firehead.barry.input.symbologies.EanUpcOptions.SupplementPolicy;
import de.firehead.barry.internal.SelectionWords;
import de.firehead.barry.output.*;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collection;
import java.util.Collections;
import java.util.EnumSet;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Optional;
import java.util.OptionalInt;
import java.util.OptionalLong;
import java.util.Properties;
import java.util.Set;
import java.util.StringJoiner;
import java.util.stream.Collectors;
import java.util.zip.GZIPInputStream;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.junit.runners.Parameterized;

/** Real JNI full-image decoding, never supplied truth as inference input. */
@RunWith(Parameterized.class)
public final class SupportedFormatsTest {
    private static final Properties SAMPLES = samples();
    private final int index;
    private final String label;

    /**
     * Stores the zero-based sample manifest index and diagnostic filename label for one
     * parameterized full-image decoding case.
     */
    public SupportedFormatsTest(final int index, final String label) {
        this.index = index;
        this.label = label;
    }

    @Parameterized.Parameters(name = "{1}")
    /**
     * Returns one parameter row per frozen sample: zero-based manifest index and resource filename
     * used as the JUnit case label.
     */
    public static Collection<Object[]> inputs() {
        final List<Object[]> values = new ArrayList<Object[]>();
        boolean namedIata = false;
        for (int i = 0; i < Integer.parseInt(SAMPLES.getProperty("count")); i++) {
            values.add(new Object[] {i, SAMPLES.getProperty("fixture." + i + ".file")});
            namedIata |= "itf-iata-00123".equals(SAMPLES.getProperty("fixture." + i + ".role"));
        }
        if (!namedIata) throw new IllegalStateException("missing authenticated IATA 00123 fixture");
        return values;
    }

    private static Properties samples() {
        final Properties values = new Properties();
        try (final InputStream input = SupportedFormatsTest.class.getResourceAsStream("/fixtures/samples.properties")) {
            if (input == null) throw new IllegalStateException("missing authenticated sample resources");
            values.load(input);
            return values;
        } catch (final Exception error) {
            throw new ExceptionInInitializerError(error);
        }
    }

    private String field(final String name) {
        return SAMPLES.getProperty("fixture." + index + "." + name);
    }

    private byte[] pixels() throws Exception {
        try (final InputStream input = new GZIPInputStream(
                getClass().getResourceAsStream("/fixtures/" + field("file")));
             final ByteArrayOutputStream bytes = new ByteArrayOutputStream()) {
            final byte[] block = new byte[8192];
            int count;
            while ((count = input.read(block)) != -1) bytes.write(block, 0, count);
            return bytes.toByteArray();
        }
    }

    private static byte[] hex(final String text) {
        final byte[] bytes = new byte[text.length() / 2];
        for (int i = 0; i < bytes.length; i++) {
            bytes[i] = (byte) Integer.parseInt(text.substring(i * 2, i * 2 + 2), 16);
        }
        return bytes;
    }

    private static Optional<byte[]> exactPayload(final BarcodeDetails details) {
        return details instanceof ExactPayloadDetails
                ? Optional.of(((ExactPayloadDetails) details).getPayloadBytes()) : Optional.empty();
    }

    @Test
    /**
     * Scans the complete fixture image without supplying truth geometry. Checks exact format,
     * payload (including subtype and variant evidence), polygon IoU of at least 0.80,
     * defensive copies and retained ownership across a deadline call and close.
     */
    public void decodesTypedPayloadAndGeometryWithOwnedSnapshots() throws Exception {
        final byte[] input = pixels();
        final byte[] original = input.clone();
        final int width = Integer.parseInt(field("width"));
        final int height = Integer.parseInt(field("height"));
        final Barcode retained;
        final double[] retainedCorners;
        final Optional<byte[]> retainedPayload;
        final String expectedType = field("symbology");
        final String expectedText = new String(hex(field("textHex")), StandardCharsets.UTF_8);
        try (final Scanner scanner = new Scanner()) {
            final boolean retail = expectedType.equals("EAN_UPC");
            final ScanOptions scan = retail && optionalField("retailSupplement").isPresent()
                    ? ScanOptions.builder().symbologies(selectionWithDefaults(
                            scanner.getSupportedSymbologies(), SupplementPolicy.READ_IF_FOUND)).build()
                    : ScanOptions.defaults();
            final DecodingResult result = scanner.scanGray(input, width, height, width, scan);
            assertTrue(label, result.getStopReason().isPresent());
            assertNotEquals(label, Optional.of(LocalizationStop.DEADLINE), result.getStopReason());
            assertEquals(label + " exact multiplicity", 1, result.getBarcodes().size());
            retained = result.getBarcodes().get(0);
            assertEquals(label, Symbology.valueOf(expectedType), retained.getSymbology());
            final String hasText = field("hasText");
            assertEquals(label, hasText == null || Boolean.parseBoolean(hasText)
                    ? Optional.of(expectedText) : Optional.empty(), retained.getText());
            retainedCorners = retained.getCorners();
            final double[] truth = corners("corners");
            assertTrue(label + " polygon IoU=" + iou(retainedCorners, truth),
                       iou(retainedCorners, truth) >= 0.80);
            assertTrue(retained.getLeft() >= 0 && retained.getRight() <= width && retained.getLeft() < retained.getRight());
            assertTrue(retained.getTop() >= 0 && retained.getBottom() <= height && retained.getTop() < retained.getBottom());
            retainedPayload = exactPayload(retained.getDetails());
            assertEquals(label, EnumSet.of(Symbology.DATA_MATRIX, Symbology.PDF417, Symbology.AZTEC,
                    Symbology.MAXICODE, Symbology.DOTCODE).contains(retained.getSymbology()),
                    retainedPayload.isPresent());
            if (expectedType.equals("DATA_MATRIX")) {
                assertTrue(retained.getDetails() instanceof DataMatrixDetails);
                final DataMatrixDetails details = (DataMatrixDetails) retained.getDetails();
                assertArrayEquals(hex(field("payloadHex")), retainedPayload.get());
                assertEquals(Boolean.parseBoolean(field("hasText")), details.isTextAvailable());
                assertEquals(Integer.parseInt(field("rows")), details.getRows());
                assertEquals(Integer.parseInt(field("columns")), details.getColumns());
            } else if (expectedType.equals("QR_CODE")) {
                assertTrue(retained.getDetails() instanceof QRDetails);
                final QRDetails qr = (QRDetails) retained.getDetails();
                // Checked-in historical samples were independently generated as Model 2.
                final QrSubtype subtype = QrSubtype.valueOf(
                        Optional.ofNullable(field("qrSubtype")).orElse("MODEL_2"));
                assertEquals(label, subtype, qr.getSubtype());
                assertEquals(label, Integer.parseInt(field("qrVersion")), qr.getVersion());
                assertEquals(label, field("qrErrorCorrection"), qr.getErrorCorrection());
                assertEquals(label, Integer.parseInt(field("qrMask")), qr.getMask());
                if ("qr_code-000000.gray.gz".equals(label))
                    exerciseQrSelection(scanner, input, width, height, truth, subtype, expectedText);
            } else if (expectedType.equals("PDF417")) {
                assertTrue(retained.getDetails() instanceof Pdf417Details);
                final Pdf417Details pdf = (Pdf417Details) retained.getDetails();
                assertEquals(label, field("pdf417Variant"),
                        pdf.getVariant().name().toLowerCase(java.util.Locale.ROOT));
                assertArrayEquals(hex(field("payloadHex")), retainedPayload.get());
            } else if (expectedType.equals("AZTEC")) {
                assertTrue(retained.getDetails() instanceof AztecDetails);
                final AztecDetails details = (AztecDetails) retained.getDetails();
                assertArrayEquals(hex(field("payloadHex")), retainedPayload.get());
                assertEquals(Boolean.parseBoolean(field("hasText")), details.isTextAvailable());
                assertEquals(Boolean.parseBoolean(field("compact")), details.isCompact());
                assertEquals(Integer.parseInt(field("layers")), details.getLayers());
            } else if (expectedType.equals("MAXICODE")) {
                assertTrue(retained.getDetails() instanceof MaxiCodeDetails);
                checkMaxiCode(retained);
                if ("maxicode-carrier.gray.gz".equals(label))
                    exerciseMaxiCodeSelection(scanner, input, width, height, truth);
            } else if (expectedType.equals("GS1_DATABAR")) {
                checkDataBar(retained);
            } else if (expectedType.equals("DOTCODE")) {
                checkDotCode(retained);
                if ("dotcode-barry42".equals(field("role"))
                        || "dotcode-binary-opaque".equals(field("role")))
                    exerciseDotCodeSelection(scanner, input, width, height, truth);
            } else if (retail) {
                checkEanUpc(retained, optionalField("retailSupplement"));
                if ("ean-upc-ean-13-4-05".equals(field("role"))
                        || "ean-upc-ean-13-4-00003".equals(field("role")))
                    exerciseRetailSelection(scanner, input, width, height, truth);
            } else if (expectedType.equals("ITF")) {
                checkItf(retained, expectedText);
                if ("itf-iata-00123".equals(field("role")))
                    exerciseItfSelection(scanner, input, width, height, truth);
            } else {
                assertTrue(retained.getDetails() instanceof LinearDetails);
                final LinearDetails details = (LinearDetails) retained.getDetails();
                assertTrue(details.getVotes() >= 2 && details.getScanlines() >= details.getVotes());
            }
            final double[] exposed = retained.getCorners();
            exposed[0] = Double.NaN;
            assertArrayEquals(retainedCorners, retained.getCorners(), 0.0);
            if (retainedPayload.isPresent() && retainedPayload.get().length != 0) {
                final byte[] exposedPayload = exactPayload(retained.getDetails()).get();
                exposedPayload[0] ^= 0x7f;
                assertArrayEquals(retainedPayload.get(), exactPayload(retained.getDetails()).get());
            }
            // An invalidating finite operation must not mutate a retained snapshot.
            final DecodingResult deadline = scanner.scanGray(input, width, height, width,
                    ScanOptions.builder().budgetMs(1).build());
            assertEquals(Optional.of(LocalizationStop.DEADLINE), deadline.getStopReason());
            assertTrue(deadline.getBarcodes().isEmpty());
            assertArrayEquals(original, input);
        }
        assertArrayEquals(retainedCorners, retained.getCorners(), 0.0);
        final Optional<byte[]> afterClose = exactPayload(retained.getDetails());
        assertEquals(retainedPayload.isPresent(), afterClose.isPresent());
        if (retainedPayload.isPresent()) assertArrayEquals(retainedPayload.get(), afterClose.get());
        if (expectedType.equals("MAXICODE")) checkMaxiCode(retained);
        if (expectedType.equals("GS1_DATABAR")) checkDataBar(retained);
        if (expectedType.equals("DOTCODE")) checkDotCode(retained);
        if (expectedType.equals("EAN_UPC")) checkEanUpc(retained, optionalField("retailSupplement"));
        if (expectedType.equals("ITF")) checkItf(retained, expectedText);
    }

    private double[] corners(final String key) {
        final String[] coordinates = field(key).split(",");
        final double[] quad = new double[8];
        assertEquals(label + " " + key, quad.length, coordinates.length);
        for (int i = 0; i < quad.length; i++) quad[i] = Double.parseDouble(coordinates[i]);
        return quad;
    }

    private void checkEanUpc(final Barcode barcode, final Optional<String> supplement) {
        assertEquals(label, Symbology.EAN_UPC, barcode.getSymbology());
        assertTrue(label, barcode.getDetails() instanceof EanUpcDetails);
        final EanUpcDetails details = (EanUpcDetails) barcode.getDetails();
        assertTrue(label, details.isTextAvailable());
        assertEquals(label, EanUpcSubtype.valueOf(field("retailSubtype")), details.getSubtype());
        assertEquals(label, supplement, details.getSupplement());
        assertEquals(label, Optional.of(field("retailPrimary") + supplement.orElse("")),
                barcode.getText());
        assertTrue(label, details.getVotes() >= 2 && details.getVotes() <= details.getScanlines()
                && details.getScanlines() <= 21);
    }

    private void checkItf(final Barcode barcode, final String text) {
        assertEquals(label, Symbology.ITF, barcode.getSymbology());
        assertTrue(label, barcode.getDetails() instanceof ItfDetails);
        final ItfDetails details = (ItfDetails) barcode.getDetails();
        assertTrue(label, details.isTextAvailable());
        assertEquals(label, ItfSubtype.valueOf(field("itfSubtype")), details.getSubtype());
        assertEquals(label, Optional.of(text), barcode.getText());
        assertTrue(label, details.getVotes() >= 2 && details.getVotes() <= details.getScanlines()
                && details.getScanlines() <= 21);
    }

    private static SymbologySelection selectionWithDefaults(final Set<Symbology> families,
            final SupplementPolicy retailPolicy) {
        final Set<SymbologyOptions> selection = new LinkedHashSet<>();
        for (final Symbology family : families) {
            selection.add(family == Symbology.EAN_UPC
                    ? EanUpcOptions.builder().supplement(retailPolicy).build()
                    : SymbologyOptions.defaultsFor(family));
        }
        return SymbologySelection.builder().symbologies(selection).build();
    }

    private void exerciseQrSelection(final Scanner scanner, final byte[] input, final int width,
            final int height, final double[] truth, final QrSubtype subtype, final String text) {
        final List<Region> supplied = Collections.singletonList(Region.fromCorners(truth, width, height));
        final ByteBuffer direct = ByteBuffer.allocateDirect(input.length);
        direct.put(input).flip();
        try (final RegionDecoder decoder = new RegionDecoder()) {
            for (final Set<QrSubtype> qr : Arrays.asList(EnumSet.of(subtype),
                    EnumSet.complementOf(EnumSet.of(subtype)), EnumSet.noneOf(QrSubtype.class))) {
                final QrOptions settings = QrOptions.builder()
                        .subtypes(SubtypeSelection.<QrSubtype>builder().subtypes(qr).build()).build();
                final ScanOptions scan = ScanOptions.builder().symbologies(settings).build();
                final DecodeOptions decode = DecodeOptions.builder().symbologies(settings).build();
                final boolean accepted = qr.contains(subtype);
                for (final DecodingResult result : Arrays.asList(
                        scanner.scanGray(input, width, height, width, scan),
                        scanner.scanGray(direct, width, height, width, scan),
                        decoder.decodeRegionsGray(input, width, height, width, supplied, decode),
                        decoder.decodeRegionsGray(direct, width, height, width, supplied, decode))) {
                    assertEquals(qr.toString(), accepted ? 1 : 0, result.getBarcodes().size());
                    if (accepted) {
                        final Barcode barcode = result.getBarcodes().get(0);
                        assertEquals(Optional.of(text), barcode.getText());
                        assertEquals(subtype, ((QRDetails) barcode.getDetails()).getSubtype());
                    }
                }
                final LocalizationOptions locate = LocalizationOptions.builder()
                        .symbologies(settings).build();
                final List<Region> regions =
                        scanner.findRegionsGray(input, width, height, width, locate).getRegions();
                compareRegions(regions,
                        scanner.findRegionsGray(direct, width, height, width, locate).getRegions());
                if (accepted)
                    assertTrue(regions.stream().anyMatch(
                            (final Region region) -> iou(region.getCorners(), truth) >= 0.80));
                else if (qr.isEmpty())
                    assertTrue(regions.isEmpty());
            }
        }
        assertEquals(0, direct.position());
        assertEquals(input.length, direct.limit());
    }

    private void exerciseItfSelection(final Scanner scanner, final byte[] input, final int width,
            final int height, final double[] truth) {
        final List<Region> supplied = Collections.singletonList(
                Region.fromCorners(truth, width, height));
        final ByteBuffer direct = ByteBuffer.allocateDirect(input.length + 8);
        direct.position(4);
        direct.put(input);
        direct.limit(direct.position());
        direct.position(4);
        final ScanOptions sparse = ScanOptions.builder().budgetMs(100).symbologies(
                ItfOptions.builder().subtypes(ItfSubtype.IATA_2_OF_5).minLength(5).maxLength(5).build(),
                Code128Options.defaults()).build();
        assertEquals(OptionalLong.of(100), sparse.getBudgetMs());
        final SymbologySelection requested = sparse.getSymbologies().get();
        assertEquals(2, requested.getSymbologies().size());
        assertEquals(EnumSet.of(Symbology.ITF, Symbology.CODE_128), requested.getSymbologies()
                .stream().map(SymbologyOptions::getSymbology).collect(Collectors.toSet()));
        final SelectionWords words = SelectionWords.wordsOf(requested);
        assertEquals(0x40010, words.enabledMask);
        assertEquals(2, words.itfSubtypes);
        assertEquals(5, words.itfMinLength);
        assertEquals(5, words.itfMaxLength);
        List<Region> unrestrictedRegions = Collections.emptyList();
        try (final RegionDecoder decoder = new RegionDecoder()) {
            for (final int[] bounds : new int[][] {{-1, -1}, {5, 5}, {5, -1}, {0, 5},
                    {6, -1}, {-1, 4}, {-1, 0}}) {
                final boolean accepted = bounds[0] <= 5 && (bounds[1] < 0 || bounds[1] >= 5);
                final ItfOptions itf = ItfOptions.builder().subtypes(ItfSubtype.IATA_2_OF_5)
                        .minLength(optionalBound(bounds[0])).maxLength(optionalBound(bounds[1])).build();
                final ScanOptions scan = ScanOptions.builder().symbologies(itf).build();
                final DecodeOptions decode = DecodeOptions.builder().symbologies(itf).build();
                for (final DecodingResult result : Arrays.asList(
                        scanner.scanGray(input, width, height, width, scan),
                        scanner.scanGray(direct, width, height, width, scan),
                        decoder.decodeRegionsGray(input, width, height, width, supplied, decode),
                        decoder.decodeRegionsGray(direct, width, height, width, supplied, decode))) {
                    assertEquals(label + " " + Arrays.toString(bounds), accepted ? 1 : 0,
                            result.getBarcodes().size());
                    if (accepted) {
                        final Barcode barcode = result.getBarcodes().get(0);
                        checkItf(barcode, "00123");
                        assertTrue(label, iou(barcode.getCorners(), truth) >= 0.80);
                    }
                }
                final LocalizationOptions locate = LocalizationOptions.builder().symbologies(itf).build();
                final List<Region> found = scanner.findRegionsGray(input, width, height, width,
                        locate).getRegions();
                final List<Region> foundDirect = scanner.findRegionsGray(direct, width, height,
                        width, locate).getRegions();
                if (bounds[0] == -1 && bounds[1] == -1) {
                    assertFalse(label, found.isEmpty());
                    unrestrictedRegions = found;
                }
                compareRegions(unrestrictedRegions, found);
                compareRegions(unrestrictedRegions, foundDirect);
            }
            for (final Set<ItfSubtype> subtypes : Arrays.asList(
                    EnumSet.noneOf(ItfSubtype.class), EnumSet.of(ItfSubtype.STANDARD))) {
                final ItfOptions itf = ItfOptions.builder().subtypes(
                        SubtypeSelection.<ItfSubtype>builder().subtypes(subtypes).build()).build();
                assertTrue(label, scanner.scanGray(input, width, height, width,
                        ScanOptions.builder().symbologies(itf).build()).getBarcodes().isEmpty());
                assertTrue(label, decoder.decodeRegionsGray(direct, width, height, width, supplied,
                        DecodeOptions.builder().symbologies(itf).build()).getBarcodes().isEmpty());
            }
            final ScanOptions.Builder scan = ScanOptions.builder();
            final DecodeOptions.Builder decode = DecodeOptions.builder();
            final LocalizationOptions.Builder locate = LocalizationOptions.builder();
            assertEquals(label, 1, scanner.scanGray(input, width, height, width, scan.build())
                    .getBarcodes().size());
            assertEquals(label, 1, decoder.decodeRegionsGray(direct, width, height, width, supplied,
                    decode.build()).getBarcodes().size());
            final List<Region> defaultRegions = scanner.findRegionsGray(direct, width, height,
                    width, locate.build()).getRegions();
            assertFalse(defaultRegions.isEmpty());
            assertTrue(scanner.scanGray(input, width, height, width, scan.symbologies().build())
                    .getBarcodes().isEmpty());
            assertTrue(decoder.decodeRegionsGray(direct, width, height, width, supplied,
                    decode.symbologies().build()).getBarcodes().isEmpty());
            assertTrue(scanner.findRegionsGray(direct, width, height, width,
                    locate.symbologies().build()).getRegions().isEmpty());
            final DecodingResult reused = scanner.scanGray(input, width, height, width,
                    scan.symbologies(Optional.empty()).build());
            assertEquals(label, 1, decoder.decodeRegionsGray(direct, width, height, width, supplied,
                    decode.symbologies(Optional.empty()).build()).getBarcodes().size());
            compareRegions(defaultRegions, scanner.findRegionsGray(direct, width, height,
                    width, locate.symbologies(Optional.empty()).build()).getRegions());
            assertEquals(label, 1, reused.getBarcodes().size());
            checkItf(reused.getBarcodes().get(0), "00123");
        }
        assertEquals(label, 4, direct.position());
        assertEquals(label, input.length + 4, direct.limit());
    }

    private static OptionalInt optionalBound(final int bound) {
        return bound == -1 ? OptionalInt.empty() : OptionalInt.of(bound);
    }

    private void compareRegions(final List<Region> expected, final List<Region> actual) {
        assertEquals(label, expected.size(), actual.size());
        for (int i = 0; i < actual.size(); i++)
            assertArrayEquals(label, expected.get(i).getCorners(), actual.get(i).getCorners(), 0.0);
    }

    private void exerciseRetailSelection(final Scanner scanner, final byte[] input,
            final int width, final int height, final double[] combined) {
        final double[] primary = corners("primaryCorners");
        final List<Region> supplied = Collections.singletonList(
                Region.fromCorners(primary, width, height));
        final ByteBuffer direct = ByteBuffer.allocateDirect(input.length + 8);
        direct.position(4);
        direct.put(input);
        direct.limit(direct.position());
        direct.position(4);
        final String suffix = optionalField("retailSupplement").get();
        final EanUpcSubtype subtype = EanUpcSubtype.valueOf(field("retailSubtype"));
        final DecodingResult defaults = scanner.scanGray(input, width, height, width);
        assertEquals(label, 1, defaults.getBarcodes().size());
        final Barcode defaultRecord = defaults.getBarcodes().get(0);
        checkEanUpc(defaultRecord, Optional.empty());
        assertTrue(label, iou(defaultRecord.getCorners(), primary) >= 0.80);
        try (final RegionDecoder decoder = new RegionDecoder()) {
            for (final SupplementPolicy policy : SupplementPolicy.values()) {
                final EanUpcOptions retail = EanUpcOptions.builder().subtypes(subtype)
                        .supplement(policy).build();
                final ScanOptions scan = ScanOptions.builder().symbologies(retail).build();
                final DecodeOptions decode = DecodeOptions.builder().symbologies(retail).build();
                final boolean misses = (policy == SupplementPolicy.REQUIRE_2 && suffix.length() != 2)
                        || (policy == SupplementPolicy.REQUIRE_5 && suffix.length() != 5);
                final Optional<String> expectedSuffix = policy == SupplementPolicy.IGNORE
                        ? Optional.empty() : Optional.of(suffix);
                final double[] truth = expectedSuffix.isPresent() ? combined : primary;
                for (final DecodingResult result : Arrays.asList(
                        scanner.scanGray(input, width, height, width, scan),
                        scanner.scanGray(direct, width, height, width, scan),
                        decoder.decodeRegionsGray(input, width, height, width, supplied, decode),
                        decoder.decodeRegionsGray(direct, width, height, width, supplied, decode))) {
                    assertEquals(label + " " + policy, misses ? 0 : 1, result.getBarcodes().size());
                    if (!misses) {
                        final Barcode barcode = result.getBarcodes().get(0);
                        checkEanUpc(barcode, expectedSuffix);
                        final double overlap = iou(barcode.getCorners(), truth);
                        assertTrue(label + " " + policy + " IoU=" + overlap, overlap >= 0.80);
                    }
                }
                if (misses) {
                    final LocalizationResult located = scanner.findRegionsGray(direct, width, height,
                            width, LocalizationOptions.builder().symbologies(retail).build());
                    assertFalse("decode-only policy suppressed localization: " + label,
                            located.getRegions().isEmpty());
                }
            }
            final EanUpcOptions.Builder retail = EanUpcOptions.builder()
                    .supplement(SupplementPolicy.READ_IF_FOUND);
            final Set<EanUpcSubtype> excludedSubtype = EnumSet.complementOf(EnumSet.of(subtype));
            for (final SymbologySelection disabled : Arrays.asList(
                    selectionWithDefaults(EnumSet.complementOf(EnumSet.of(Symbology.EAN_UPC)),
                            SupplementPolicy.IGNORE),
                    SymbologySelection.builder().symbologies(retail.subtypes().build()).build(),
                    SymbologySelection.builder().symbologies(retail.subtypes(
                            SubtypeSelection.<EanUpcSubtype>builder().subtypes(excludedSubtype)
                                    .build()).build()).build())) {
                assertTrue(label, scanner.scanGray(input, width, height, width,
                        ScanOptions.builder().symbologies(disabled).build()).getBarcodes().stream()
                        .noneMatch((final Barcode barcode) -> barcode.getSymbology() == Symbology.EAN_UPC));
                assertTrue(label, decoder.decodeRegionsGray(direct, width, height, width, supplied,
                        DecodeOptions.builder().symbologies(disabled).build()).getBarcodes().stream()
                        .noneMatch((final Barcode barcode) -> barcode.getSymbology() == Symbology.EAN_UPC));
            }
        }
        assertEquals(label, 4, direct.position());
        assertEquals(label, input.length + 4, direct.limit());
    }

    private Optional<String> optionalField(final String key) {
        final String value = field(key);
        return value.isEmpty() ? Optional.empty() : Optional.of(value);
    }

    private static String eciPairs(final MaxiCodeDetails.EciControl[] controls) {
        final StringJoiner pairs = new StringJoiner(",");
        for (final MaxiCodeDetails.EciControl e : controls)
            pairs.add(e.getOffset() + ":" + e.getAssignment());
        return pairs.toString();
    }

    private void checkMaxiCode(final Barcode barcode) {
        final MaxiCodeDetails details = (MaxiCodeDetails) barcode.getDetails();
        assertArrayEquals(label, hex(field("payloadHex")), details.getPayloadBytes());
        assertEquals(Boolean.parseBoolean(field("hasText")), details.isTextAvailable());
        assertEquals(Integer.parseInt(field("mode")), details.getMode());
        assertEquals(optionalField("postalCode"), details.getPostalCode());
        assertEquals(optionalField("countryCode"), details.getCountryCode());
        assertEquals(optionalField("serviceClass"), details.getServiceClass());
        final int sequenceIndex = Integer.parseInt(field("sequenceIndex"));
        final int sequenceCount = Integer.parseInt(field("sequenceCount"));
        assertEquals(sequenceIndex == -1 ? OptionalInt.empty() : OptionalInt.of(sequenceIndex),
                details.getSequenceIndex());
        assertEquals(sequenceCount == 0 ? OptionalInt.empty() : OptionalInt.of(sequenceCount),
                details.getSequenceCount());
        final MaxiCodeDetails.EciControl[] eci = details.getEciControls();
        assertEquals(field("eciControls"), eciPairs(eci));
        if (eci.length != 0) eci[0] = null;
        assertEquals(field("eciControls"), eciPairs(details.getEciControls()));
        if (field("primaryCorrectedCodewords") != null)
            assertEquals(Integer.parseInt(field("primaryCorrectedCodewords")),
                    details.getPrimaryCorrectedCodewords());
        if (field("secondaryCorrectedCodewords") != null)
            assertEquals(Integer.parseInt(field("secondaryCorrectedCodewords")),
                    details.getSecondaryCorrectedCodewords());
    }

    private void checkDataBar(final Barcode barcode) {
        assertTrue(label, barcode.getDetails() instanceof DataBarDetails);
        final DataBarDetails details = (DataBarDetails) barcode.getDetails();
        assertTrue(label, details.isTextAvailable() && barcode.getText().isPresent());
        assertEquals(label, DataBarDetails.Layout.valueOf(field("layout")), details.getLayout());
        assertEquals(label, Integer.parseInt(field("dataRows")), details.getDataRows());
        assertEquals(label, DataBarDetails.Linkage.valueOf(field("linkage")), details.getLinkage());
        assertEquals(label, Integer.parseInt(field("primaryLength")), details.getPrimaryLength());
        final String secondary = field("secondaryOffset");
        assertEquals(label, secondary.isEmpty() ? OptionalInt.empty()
                : OptionalInt.of(Integer.parseInt(secondary)), details.getSecondaryOffset());
        assertTrue(label, details.getVotes() >= 2 && details.getVotes() <= details.getScanlines()
                && details.getScanlines() <= 21);
        final String extra = field("extraPackets");
        final String[] expected = extra.isEmpty() ? new String[0] : extra.split(",");
        final List<DataBarDetails.Packet> packets = details.getExtraPackets();
        assertEquals(label, expected.length, packets.size());
        for (int i = 0; i < expected.length; i++) {
            final String[] pair = expected[i].split(":", -1);
            final DataBarDetails.Packet packet = packets.get(i);
            assertEquals(label, pair[0], packet.getIdentifier());
            final byte[] bytes = hex(pair[1]);
            assertArrayEquals(label, bytes, packet.getBytes());
            final byte[] exposed = packet.getBytes();
            if (exposed.length != 0) exposed[0] ^= 0x7f;
            assertArrayEquals(label, bytes, packet.getBytes());
        }
    }

    private void checkDotCode(final Barcode barcode) {
        assertEquals(label, Symbology.DOTCODE, barcode.getSymbology());
        assertTrue(label, barcode.getDetails() instanceof DotCodeDetails);
        final DotCodeDetails details = (DotCodeDetails) barcode.getDetails();
        final boolean hasText = Boolean.parseBoolean(field("hasText"));
        assertEquals(label, hasText, details.isTextAvailable());
        assertEquals(label, hasText
                ? Optional.of(new String(hex(field("textHex")), StandardCharsets.UTF_8))
                : Optional.empty(), barcode.getText());
        assertArrayEquals(label, hex(field("payloadHex")), details.getPayloadBytes());
        assertEquals(label, Integer.parseInt(field("rows")), details.getRows());
        assertEquals(label, Integer.parseInt(field("columns")), details.getColumns());
        assertEquals(label, Integer.parseInt(field("mask")), details.getMask());
        assertEquals(label, Boolean.parseBoolean(field("gs1")), details.isGs1());
        assertEquals(label, Boolean.parseBoolean(field("readerProgramming")),
                details.isReaderProgramming());
        assertEquals(label, optionalField("macroFormat"), details.getMacroFormat());
        assertEquals(label, optionalIntField("sequenceIndex"), details.getSequenceIndex());
        assertEquals(label, optionalIntField("sequenceCount"), details.getSequenceCount());
        final StringJoiner pairs = new StringJoiner(",");
        for (final AztecDetails.EciControl control : details.getEciControls())
            pairs.add(control.getOffset() + ":" + control.getAssignment());
        assertEquals(label, field("eciControls"), pairs.toString());
        final AztecDetails.EciControl[] exposed = details.getEciControls();
        if (exposed.length != 0) {
            final AztecDetails.EciControl first = exposed[0];
            exposed[0] = null;
            assertSame(first, details.getEciControls()[0]);
        }
        if (field("correctedCodewords") != null)
            assertEquals(label, Integer.parseInt(field("correctedCodewords")),
                    details.getCorrectedCodewords());
    }

    private OptionalInt optionalIntField(final String key) {
        final String value = field(key);
        return value.isEmpty() ? OptionalInt.empty() : OptionalInt.of(Integer.parseInt(value));
    }

    private void exerciseDotCodeSelection(final Scanner scanner, final byte[] input,
            final int width, final int height, final double[] truth) {
        final DotCodeOptions dot = DotCodeOptions.defaults();
        final ScanOptions selected = ScanOptions.builder().symbologies(dot).build();
        assertEquals(0x10000, SelectionWords.wordsOf(selected.getSymbologies().get()).enabledMask);
        final DecodingResult scan = scanner.scanGray(input, width, height, width, selected);
        assertEquals(label, 1, scan.getBarcodes().size());
        checkDotCode(scan.getBarcodes().get(0));
        final SymbologySelection excluded = selectionWithDefaults(
                EnumSet.complementOf(EnumSet.of(Symbology.DOTCODE)), SupplementPolicy.IGNORE);
        final ScanOptions withoutDotCode = ScanOptions.builder().symbologies(excluded).build();
        assertEquals(0xeee70, SelectionWords.wordsOf(excluded).enabledMask);
        assertTrue(scanner.scanGray(input, width, height, width, withoutDotCode).getBarcodes().isEmpty());
        assertTrue(scanner.scanGray(input, width, height, width,
                ScanOptions.builder().symbologies().build())
                .getBarcodes().isEmpty());
        final LocalizationResult located = scanner.findRegionsGray(input, width, height, width,
                LocalizationOptions.builder().symbologies(dot).build());
        assertEquals(label, 1, located.getRegions().size());
        assertTrue(label, iou(located.getRegions().get(0).getCorners(), truth) >= 0.80);
        try (final RegionDecoder decoder = new RegionDecoder()) {
            final Region region = Region.fromCorners(truth, width, height);
            final DecodingResult decoded = decoder.decodeRegionsGray(input, width, height, width,
                    Collections.singletonList(region), DecodeOptions.builder().symbologies(dot).build());
            assertEquals(0.0, decoded.getLocalizationMs(), 0.0);
            assertEquals(label, 1, decoded.getBarcodes().size());
            checkDotCode(decoded.getBarcodes().get(0));
            assertTrue(label, iou(decoded.getBarcodes().get(0).getCorners(), truth) >= 0.80);
        }
    }

    private void exerciseMaxiCodeSelection(final Scanner scanner, final byte[] input,
            final int width, final int height, final double[] truth) {
        assertTrue(scanner.getSupportedSymbologies().contains(Symbology.MAXICODE));
        final MaxiCodeOptions maxi = MaxiCodeOptions.defaults();
        final ScanOptions selected = ScanOptions.builder().symbologies(maxi).build();
        assertEquals(0x4000, SelectionWords.wordsOf(selected.getSymbologies().get()).enabledMask);
        final DecodingResult scanned = scanner.scanGray(input, width, height, width, selected);
        assertEquals(label, 1, scanned.getBarcodes().size());
        checkMaxiCode(scanned.getBarcodes().get(0));
        final SymbologySelection excluded = selectionWithDefaults(EnumSet.complementOf(
                EnumSet.of(Symbology.MAXICODE, Symbology.GS1_DATABAR, Symbology.DOTCODE)),
                SupplementPolicy.IGNORE);
        final ScanOptions previous = ScanOptions.builder().symbologies(excluded).build();
        assertEquals(0xe2e70, SelectionWords.wordsOf(excluded).enabledMask);
        assertTrue(scanner.scanGray(input, width, height, width, previous).getBarcodes().isEmpty());
        assertTrue(scanner.scanGray(input, width, height, width,
                ScanOptions.builder().symbologies().build())
                .getBarcodes().isEmpty());
        final LocalizationResult located = scanner.findRegionsGray(input, width, height, width,
                LocalizationOptions.builder().symbologies(maxi).build());
        assertEquals(label, 1, located.getRegions().size());
        final Region region = located.getRegions().get(0);
        assertTrue(iou(region.getCorners(), truth) >= 0.80);
        try (final RegionDecoder decoder = new RegionDecoder()) {
            final DecodingResult decoded = decoder.decodeRegionsGray(input, width, height, width,
                    Collections.singletonList(region), DecodeOptions.builder().symbologies(maxi).build());
            assertEquals(0.0, decoded.getLocalizationMs(), 0.0);
            assertEquals(label, 1, decoded.getBarcodes().size());
            final Barcode barcode = decoded.getBarcodes().get(0);
            assertEquals(Symbology.MAXICODE, barcode.getSymbology());
            assertArrayEquals(new byte[] {65, 29, 66}, exactPayload(barcode.getDetails()).get());
            assertEquals(Optional.of("A\u001dB"), barcode.getText());
            final MaxiCodeDetails carrier = (MaxiCodeDetails) barcode.getDetails();
            assertEquals(2, carrier.getMode());
            assertEquals(Optional.of("001234567"), carrier.getPostalCode());
            assertEquals(Optional.of("840"), carrier.getCountryCode());
            assertEquals(Optional.of("007"), carrier.getServiceClass());
            checkMaxiCode(barcode);
        }
    }

    private static double cross(final double ax, final double ay, final double bx, final double by, final double x, final double y) {
        return (bx - ax) * (y - ay) - (by - ay) * (x - ax);
    }

    private static double area(final List<double[]> polygon) {
        double sum = 0;
        for (int i = 0; i < polygon.size(); i++) {
            final double[] p = polygon.get(i), q = polygon.get((i + 1) % polygon.size());
            sum += p[0] * q[1] - p[1] * q[0];
        }
        return Math.abs(sum) * 0.5;
    }

    private static List<double[]> points(final double[] corners) {
        final List<double[]> polygon = new ArrayList<double[]>();
        for (int i = 0; i < 8; i += 2) polygon.add(new double[] {corners[i], corners[i + 1]});
        return polygon;
    }

    /**
     * Clips the detected polygon against each clockwise truth edge using
     * half-plane intersections, then compares polygon areas. This evaluates
     * rotated barcode-body geometry rather than rewarding overlapping boxes.
     */
    static double iou(final double[] left, final double[] right) {
        List<double[]> polygon = points(left);
        for (int edge = 0; edge < 8 && !polygon.isEmpty(); edge += 2) {
            final int next = (edge + 2) % 8;
            final double ax = right[edge], ay = right[edge + 1];
            final double bx = right[next], by = right[next + 1];
            final List<double[]> clipped = new ArrayList<double[]>();
            double[] previous = polygon.get(polygon.size() - 1);
            double before = cross(ax, ay, bx, by, previous[0], previous[1]);
            for (final double[] current : polygon) {
                final double after = cross(ax, ay, bx, by, current[0], current[1]);
                if ((before >= 0) != (after >= 0)) {
                    final double t = before / (before - after);
                    clipped.add(new double[] {previous[0] + t * (current[0] - previous[0]),
                                             previous[1] + t * (current[1] - previous[1])});
                }
                if (after >= 0) clipped.add(current);
                previous = current;
                before = after;
            }
            polygon = clipped;
        }
        final double intersection = area(polygon);
        return intersection / (area(points(left)) + area(points(right)) - intersection);
    }
}
