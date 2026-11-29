// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry;

import de.firehead.barry.symbologies.Symbology;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.Collections;
import java.util.Optional;
import java.util.OptionalLong;
import java.util.Properties;
import java.util.zip.GZIPInputStream;
import de.firehead.barry.input.DecodeOptions;
import de.firehead.barry.input.LocalizationOptions;
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.output.Barcode;
import de.firehead.barry.output.DecodingResult;
import de.firehead.barry.output.DataMatrixDetails;
import de.firehead.barry.output.EanUpcDetails;
import de.firehead.barry.output.LocalizationResult;
import org.junit.Test;
import static org.junit.Assert.*;

/** Actual JNI image-window controls using independent frozen barcode truth. */
public class ImageBoundaryTest {
    /** Independent test pixels and expected metadata, never inference hints. */
    public static final class Fixture {
        public final int width;
        public final int height;
        public final int rows;
        public final int columns;
        public final int qrVersion;
        public final int qrMask;
        public final String text;
        public final String symbology;
        public final String qrErrorCorrection;
        public final byte[] pixels;
        public final byte[] payload;
        public final boolean hasText;
        public final Region region;

        Fixture(final Properties properties, final int index) throws Exception {
            final String prefix = "fixture." + index + ".";
            width = Integer.parseInt(properties.getProperty(prefix + "width"));
            height = Integer.parseInt(properties.getProperty(prefix + "height"));
            text = new String(hex(properties.getProperty(prefix + "textHex")), StandardCharsets.UTF_8);
            symbology = properties.getProperty(prefix + "symbology");
            payload = hex(properties.getProperty(prefix + "payloadHex"));
            hasText = Boolean.parseBoolean(properties.getProperty(prefix + "hasText"));
            rows = Integer.parseInt(properties.getProperty(prefix + "rows"));
            columns = Integer.parseInt(properties.getProperty(prefix + "columns"));
            qrVersion = Integer.parseInt(properties.getProperty(prefix + "qrVersion", "0"));
            qrMask = Integer.parseInt(properties.getProperty(prefix + "qrMask", "-1"));
            qrErrorCorrection = properties.getProperty(prefix + "qrErrorCorrection", "");
            final double[] corners = new double[8];
            final String[] values = properties.getProperty(prefix + "corners").split(",");
            for (int i = 0; i < 8; i++) corners[i] = Double.parseDouble(values[i]);
            region = new Region(0, 0, width, height, corners);
            final String resource = "/fixtures/" + properties.getProperty(prefix + "file");
            try (final InputStream input = new GZIPInputStream(
                    ImageBoundaryTest.class.getResourceAsStream(resource))) {
                final ByteArrayOutputStream output = new ByteArrayOutputStream();
                final byte[] block = new byte[8192];
                int count;
                while ((count = input.read(block)) != -1) output.write(block, 0, count);
                pixels = output.toByteArray();
            }
            assertEquals(width * height, pixels.length);
        }
    }

    public static Fixture fixture(final int index) throws Exception { return fixture("samples", index); }

    public static Fixture fixture(final String manifest, final int index) throws Exception {
        final Properties properties = new Properties();
        try (final InputStream input = ImageBoundaryTest.class.getResourceAsStream(
                "/fixtures/" + manifest + ".properties")) {
            assertNotNull(input);
            properties.load(input);
        }
        return new Fixture(properties, index);
    }

    public static byte[] hex(final String text) {
        final byte[] bytes = new byte[text.length() / 2];
        for (int i = 0; i < bytes.length; i++)
            bytes[i] = (byte) Integer.parseInt(text.substring(i * 2, i * 2 + 2), 16);
        return bytes;
    }

    static Barcode only(final DecodingResult result, final Fixture fixture) {
        assertEquals(1, result.getBarcodes().size());
        final Barcode barcode = result.getBarcodes().get(0);
        assertEquals(fixture.hasText ? Optional.of(fixture.text) : Optional.empty(),
                barcode.getText());
        assertEquals(Symbology.valueOf(fixture.symbology), barcode.getSymbology());
        return barcode;
    }

    static void sameRetail(final Barcode expected, final Barcode actual) {
        assertEquals(expected.getText(), actual.getText());
        assertEquals(expected.getSymbology(), actual.getSymbology());
        assertEquals(expected.getLeft(), actual.getLeft());
        assertEquals(expected.getTop(), actual.getTop());
        assertEquals(expected.getRight(), actual.getRight());
        assertEquals(expected.getBottom(), actual.getBottom());
        assertArrayEquals(expected.getCorners(), actual.getCorners(), 0.0);
        assertEquals(expected.getFitError(), actual.getFitError(), 0.0);
        assertTrue(actual.getDetails() instanceof EanUpcDetails);
        final EanUpcDetails first = (EanUpcDetails) expected.getDetails();
        final EanUpcDetails second = (EanUpcDetails) actual.getDetails();
        assertEquals(first.getSubtype(), second.getSubtype());
        assertEquals(first.getSupplement(), second.getSupplement());
        assertEquals(first.getVotes(), second.getVotes());
        assertEquals(first.getScanlines(), second.getScanlines());
        assertTrue(second.isTextAvailable());
    }

    static void sameRegions(final LocalizationResult expected, final LocalizationResult actual) {
        assertEquals(expected.isComplete(), actual.isComplete());
        assertEquals(expected.getStopReason(), actual.getStopReason());
        assertFalse(expected.getRegions().isEmpty());
        assertEquals(expected.getRegions().size(), actual.getRegions().size());
        for (int i = 0; i < expected.getRegions().size(); i++) {
            final Region a = expected.getRegions().get(i);
            final Region b = actual.getRegions().get(i);
            assertArrayEquals(a.getCorners(), b.getCorners(), 0.0);
            assertEquals(a.getLeft(), b.getLeft());
            assertEquals(a.getTop(), b.getTop());
            assertEquals(a.getRight(), b.getRight());
            assertEquals(a.getBottom(), b.getBottom());
        }
    }

    static void invalid(final Runnable action, final String message) {
        try { action.run(); fail("expected validation failure"); }
        catch (final IllegalArgumentException expected) { assertEquals(message, expected.getMessage()); }
    }

    @Test public void directSlicesReadOnlyWindowsAndMinimalLastRowDecodeExactly() throws Exception {
        final Fixture fixture = fixture(0);
        final int stride = fixture.width + 13;
        final int length = (fixture.height - 1) * stride + fixture.width;
        final byte[] padded = new byte[length];
        Arrays.fill(padded, (byte) 0x55);
        for (int y = 0; y < fixture.height; y++)
            System.arraycopy(fixture.pixels, y * fixture.width, padded, y * stride, fixture.width);
        final byte[] before = padded.clone();
        final ByteBuffer allocation = ByteBuffer.allocateDirect(length + 41);
        allocation.position(17);
        allocation.limit(17 + length + 7);
        final ByteBuffer slice = allocation.slice();
        slice.position(3);
        slice.put(padded);
        slice.limit(3 + length);
        slice.position(3);
        final ByteBuffer readOnly = slice.asReadOnlyBuffer();
        final int position = readOnly.position();
        final int limit = readOnly.limit();
        final DecodingResult retained;
        try (final Scanner scanner = new Scanner(); final RegionDecoder decoder = new RegionDecoder()) {
            final Barcode array = only(scanner.scanGray(padded, fixture.width, fixture.height, stride), fixture);
            retained = scanner.scanGray(readOnly, fixture.width, fixture.height, stride);
            sameRetail(array, only(retained, fixture));
            final LocalizationResult localized = scanner.findRegionsGray(
                    readOnly, fixture.width, fixture.height, stride);
            assertFalse(localized.getRegions().isEmpty());
            final DecodingResult supplied = decoder.decodeRegionsGray(readOnly, fixture.width,
                    fixture.height, stride, Collections.singletonList(fixture.region));
            only(supplied, fixture);
            assertEquals(0.0, supplied.getLocalizationMs(), 0.0);
            assertTrue(decoder.decodeRegionsGray(readOnly, fixture.width, fixture.height, stride,
                    Collections.<Region>emptyList()).getBarcodes().isEmpty());
        }
        only(retained, fixture);
        assertEquals(position, readOnly.position());
        assertEquals(limit, readOnly.limit());
        assertArrayEquals(before, padded);
        final byte[] after = new byte[length];
        readOnly.duplicate().get(after);
        assertArrayEquals(before, after);
        try { retained.getBarcodes().clear(); fail("mutable results"); }
        catch (final UnsupportedOperationException expected) { }
        final double[] corners = retained.getBarcodes().get(0).getCorners();
        final double first = corners[0];
        corners[0] += 123;
        assertEquals(first, retained.getBarcodes().get(0).getCorners()[0], 0.0);
    }

    @Test public void prefixedArrayWindowPreservesPixelsAndOwnedEvidence() throws Exception {
        final Fixture fixture = fixture(0);
        final int prefix = 19;
        final int stride = fixture.width + 7;
        final int length = (fixture.height - 1) * stride + fixture.width;
        final byte[] window = new byte[prefix + length + 23];
        Arrays.fill(window, (byte) 0x6a);
        for (int y = 0; y < fixture.height; y++)
            System.arraycopy(fixture.pixels, y * fixture.width, window, prefix + y * stride, fixture.width);
        final byte[] before = window.clone();
        try (final Scanner scanner = new Scanner(); final RegionDecoder decoder = new RegionDecoder()) {
            final Barcode ordinary = only(scanner.scanGray(
                    fixture.pixels, fixture.width, fixture.height, fixture.width), fixture);
            final Barcode offset = only(scanner.scanGray(window, prefix, fixture.width, fixture.height,
                    stride, ScanOptions.defaults()), fixture);
            sameRetail(ordinary, offset);
            invalid(() -> scanner.scanGray(window, -1, fixture.width, fixture.height, stride),
                    "image buffer too small");
            invalid(() -> scanner.scanGray(window, window.length + 1, fixture.width, fixture.height,
                    stride), "image buffer too small");
            invalid(() -> scanner.scanGray(window, prefix + 24, fixture.width, fixture.height, stride),
                    "image buffer too small");
            final byte[] minimal = Arrays.copyOf(window, prefix + length);
            sameRetail(ordinary, only(scanner.scanGray(minimal, prefix, fixture.width, fixture.height,
                    stride), fixture));
            final LocalizationResult localized = scanner.findRegionsGray(fixture.pixels, fixture.width,
                    fixture.height, fixture.width);
            sameRegions(localized, scanner.findRegionsGray(minimal, prefix, fixture.width,
                    fixture.height, stride));
            final Region outside = Region.fromCorners(new double[] {-4,2, -4,9, 3,9, 3,2},
                    fixture.width, fixture.height);
            final java.util.List<Region> proposals = Arrays.asList(outside, fixture.region);
            final DecodingResult decoded = decoder.decodeRegionsGray(minimal, prefix, fixture.width,
                    fixture.height, stride, proposals);
            sameRetail(only(decoder.decodeRegionsGray(fixture.pixels, fixture.width, fixture.height,
                    fixture.width, Collections.singletonList(fixture.region)), fixture), only(decoded, fixture));
            assertEquals(0.0, decoded.getLocalizationMs(), 0.0);
        }
        assertArrayEquals(before, window);
    }

    @Test public void minimallyPaddedWindowPreservesBinaryEvidenceAfterClose() throws Exception {
        final Fixture f = fixture("edges", 2);
        final int stride = f.width + 11;
        final int offset = stride + 3;
        final byte[] parent = new byte[offset + (f.height - 1) * stride + f.width];
        for (int y = 0; y < f.height; y++)
            System.arraycopy(f.pixels, y * f.width, parent, offset + y * stride, f.width);
        final Barcode retained;
        try (final RegionDecoder decoder = new RegionDecoder()) {
            final java.util.List<Region> regions = Collections.singletonList(f.region);
            final Barcode packed = only(decoder.decodeRegionsGray(f.pixels, f.width, f.height,
                    f.width, regions), f);
            retained = only(decoder.decodeRegionsGray(parent, offset, f.width, f.height, stride,
                    regions, DecodeOptions.defaults()), f);
            assertArrayEquals(packed.getCorners(), retained.getCorners(), 0.0);
            Arrays.fill(parent, (byte) 0);
            assertTrue(decoder.decodeRegionsGray(parent, offset, f.width, f.height, stride, regions,
                    DecodeOptions.builder().symbologies().build()).getBarcodes().isEmpty());
        }
        final DataMatrixDetails dm = (DataMatrixDetails) retained.getDetails();
        final byte[] first = dm.getPayloadBytes();
        assertArrayEquals(f.payload, first);
        first[0] ^= 1;
        assertArrayEquals(f.payload, dm.getPayloadBytes());
        assertFalse(retained.getText().isPresent());
    }

    @Test public void invalidImagesOptionsAndGeometryLeaveOwnersReusable() {
        final byte[] pixels = new byte[11];
        final ByteBuffer direct = ByteBuffer.allocateDirect(11);
        try (final Scanner scanner = new Scanner(); final RegionDecoder decoder = new RegionDecoder()) {
            final java.util.List<Region> none = Collections.emptyList();
            for (final int offset : new int[] {-1, 1, pixels.length, Integer.MAX_VALUE}) {
                invalid(() -> scanner.scanGray(pixels, offset, 5, 2, 6), "image buffer too small");
                invalid(() -> scanner.findRegionsGray(pixels, offset, 5, 2, 6), "image buffer too small");
                invalid(() -> decoder.decodeRegionsGray(pixels, offset, 5, 2, 6, none), "image buffer too small");
            }
            invalid(() -> scanner.findRegionsGray(pixels, 1, 1, 65535, Integer.MAX_VALUE),
                    "image buffer too small");
            invalid(() -> decoder.decodeRegionsGray(pixels, 1, 1, 65535, Integer.MAX_VALUE, none),
                    "image buffer too small");
            assertTrue(scanner.findRegionsGray(pixels, 1, 2, 2, 4,
                    LocalizationOptions.builder().symbologies().build()).getRegions().isEmpty());
            assertTrue(decoder.decodeRegionsGray(pixels, 1, 2, 2, 4, none,
                    DecodeOptions.defaults()).isComplete());
            invalid(() -> scanner.scanGray(pixels, 0, 2, 6), "invalid image dimensions");
            invalid(() -> scanner.scanGray(pixels, 5, 2, 4), "invalid stride");
            invalid(() -> scanner.scanGray(new byte[10], 5, 2, 6), "image buffer too small");
            invalid(() -> scanner.scanGray((byte[]) null, 5, 2, 6), "image buffer too small");
            invalid(() -> scanner.scanGray(ByteBuffer.wrap(pixels), 5, 2, 6), "a direct ByteBuffer is required");
            invalid(() -> scanner.scanGray(direct, 5, 2, 6, null), "invalid decoding options");
            invalid(() -> ScanOptions.builder().budgetMs(-1).build(),
                    "budgetMs must be positive when present");
            assertEquals(OptionalLong.of(Long.MAX_VALUE),
                    ScanOptions.builder().budgetMs(Long.MAX_VALUE).build().getBudgetMs());
            invalid(() -> ScanOptions.builder().maxRegions(129).build(), "maxRegions must be 1..128");
            invalid(() -> LocalizationOptions.builder().maxRegions(0).build(), "maxRegions must be 1..128");
            invalid(() -> decoder.decodeRegionsGray(pixels, 5, 2, 6, null), "at most 128 decoding regions required");
            invalid(() -> decoder.decodeRegionsGray(pixels, 5, 2, 6, Collections.singletonList(
                    new Region(0, 0, 1, 1, new double[] {0,0, 1,1, 0,1, 1,0})),
                    DecodeOptions.builder().budgetMs(1).build()), "invalid decoding region");
            assertTrue(scanner.scanGray(pixels, 5, 2, 6,
                    ScanOptions.builder().budgetMs(1).build()).getBarcodes().isEmpty());
            assertTrue(scanner.findRegionsGray(direct, 5, 2, 6,
                    LocalizationOptions.builder().budgetMs(1).build()).getRegions().isEmpty());
            assertTrue(decoder.decodeRegionsGray(direct, 5, 2, 6, Collections.<Region>emptyList()).isComplete());
        }
    }
}
