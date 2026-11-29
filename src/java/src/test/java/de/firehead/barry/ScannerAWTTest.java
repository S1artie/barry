// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry;

import de.firehead.barry.symbologies.Symbology;
import java.awt.Point;
import java.awt.image.BufferedImage;
import java.awt.image.DataBufferByte;
import java.awt.image.IndexColorModel;
import java.awt.image.Raster;
import java.awt.image.WritableRaster;
import java.util.Arrays;
import java.util.List;
import java.util.Collections;
import de.firehead.barry.input.DecodeOptions;
import de.firehead.barry.input.LocalizationOptions;
import de.firehead.barry.output.LocalizationResult;
import java.util.Optional;
import de.firehead.barry.input.ExecutionOptions;
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.output.Barcode;
import de.firehead.barry.output.DecodingResult;
import org.junit.Test;
import static org.junit.Assert.*;

/** Pixel-level conversion goldens and actual AWT-to-JNI ownership controls. */
public class ScannerAWTTest {
    private static int tint(final int v) {
        return (240 + (v & 15)) << 24 | v << 16 | Math.max(0, v - 15) << 8 | Math.min(255, v + 20);
    }

    private static int composite(final int channel, final int alpha) {
        return (channel * alpha + 255 * (255 - alpha) + 127) / 255;
    }

    private static byte referenceGray(final int argb) {
        final int a = argb >>> 24;
        return (byte) ((299 * composite(argb >>> 16 & 255, a) + 587 * composite(argb >>> 8 & 255, a)
                + 114 * composite(argb & 255, a) + 500) / 1000);
    }

    private static BufferedImage colorImage(final int type, final int width, final int height) {
        final BufferedImage parent;
        if (type == BufferedImage.TYPE_CUSTOM) {
            final java.awt.image.ComponentColorModel model = new java.awt.image.ComponentColorModel(
                    java.awt.color.ColorSpace.getInstance(java.awt.color.ColorSpace.CS_sRGB),
                    new int[] {8, 8, 8, 8}, true, false, java.awt.Transparency.TRANSLUCENT,
                    java.awt.image.DataBuffer.TYPE_BYTE);
            final WritableRaster raster = Raster.createBandedRaster(java.awt.image.DataBuffer.TYPE_BYTE,
                    width + 9, height + 2, 4, new Point(0, 0));
            parent = new BufferedImage(model, raster, false, null);
        } else if (type == BufferedImage.TYPE_BYTE_INDEXED) {
            final int[] colors = new int[256];
            for (int i = 0; i < colors.length; i++) colors[i] = tint(i);
            parent = new BufferedImage(width + 9, height + 2, type, new IndexColorModel(8,
                    colors.length, colors, 0, true, -1, java.awt.image.DataBuffer.TYPE_BYTE));
        } else {
            parent = new BufferedImage(width + 9, height + 2, type);
        }
        return parent.getSubimage(4, 1, width, height);
    }

    @Test public void colorLayoutsMatchAuthoritativeSrgbAndSurviveScratchReuse() throws Exception {
        final ImageBoundaryTest.Fixture f = ImageBoundaryTest.fixture(0);
        final List<Region> supplied = Collections.singletonList(f.region);
        try (final RegionDecoderAWT awt = new RegionDecoderAWT(); final RegionDecoder raw = new RegionDecoder()) {
            for (final int type : new int[] {BufferedImage.TYPE_INT_ARGB, BufferedImage.TYPE_4BYTE_ABGR,
                    BufferedImage.TYPE_INT_ARGB_PRE, BufferedImage.TYPE_4BYTE_ABGR_PRE,
                    BufferedImage.TYPE_INT_RGB, BufferedImage.TYPE_3BYTE_BGR, BufferedImage.TYPE_USHORT_565_RGB,
                    BufferedImage.TYPE_BYTE_INDEXED, BufferedImage.TYPE_CUSTOM}) {
                final BufferedImage image = colorImage(type, f.width, f.height);
                final int[] row = new int[f.width];
                for (int y = 0; y < f.height; y++) {
                    for (int x = 0; x < f.width; x++) row[x] = tint(f.pixels[y * f.width + x] & 255);
                    image.setRGB(0, y, f.width, 1, row, 0, f.width);
                }
                final int[] before = image.getRGB(0, 0, f.width, f.height, null, 0, f.width);
                final byte[] gray = new byte[before.length];
                for (int i = 0; i < gray.length; i++) gray[i] = referenceGray(before[i]);
                final Barcode expected = ImageBoundaryTest.only(raw.decodeRegionsGray(gray, f.width,
                        f.height, f.width, supplied), f);
                final DecodingResult actual = awt.decodeRegions(image, supplied);
                assertEquals(0.0, actual.getLocalizationMs(), 0.0);
                assertTrue(awt.decodeRegions(new BufferedImage(2, 2, type == BufferedImage.TYPE_CUSTOM
                        ? BufferedImage.TYPE_INT_RGB : type), Collections.<Region>emptyList()).isComplete());
                ImageBoundaryTest.sameRetail(expected, ImageBoundaryTest.only(actual, f));
                assertArrayEquals(before, image.getRGB(0, 0, f.width, f.height, null, 0, f.width));
            }
        }
    }

    @Test public void dataBufferOffsetAndTranslatedPaddedRasterReachJniUnchanged() throws Exception {
        final ImageBoundaryTest.Fixture fixture = ImageBoundaryTest.fixture(0);
        final int width = fixture.width + 9;
        final int height = fixture.height + 5;
        final int line = width + 13;
        final byte[] samples = new byte[17 + line * height];
        Arrays.fill(samples, (byte) 0x69);
        final DataBufferByte buffer = new DataBufferByte(samples, samples.length - 17, 17);
        final WritableRaster raster = Raster.createInterleavedRaster(buffer, width, height,
                line, 1, new int[] {0}, new Point(0, 0));
        final BufferedImage parent = new BufferedImage(
                new BufferedImage(1, 1, BufferedImage.TYPE_BYTE_GRAY).getColorModel(),
                raster, false, null);
        final BufferedImage image = parent.getSubimage(4, 2, fixture.width, fixture.height);
        assertEquals(BufferedImage.TYPE_BYTE_GRAY, image.getType());
        // Populate raw samples, not the JDK's offset-dropping optimized bulk setter.
        for (int y = 0; y < fixture.height; y++)
            for (int x = 0; x < fixture.width; x++)
                image.getRaster().setSample(x, y, 0, fixture.pixels[y * fixture.width + x] & 255);
        final byte[] before = samples.clone();
        final ExecutionOptions one = ExecutionOptions.builder().maxParticipants(1).build();
        try (final ScannerAWT scanner = new ScannerAWT(one); final RegionDecoderAWT awt = new RegionDecoderAWT(one);
                final RegionDecoder raw = new RegionDecoder(one)) {
            final Barcode expected = ImageBoundaryTest.only(scanner.scanGray(fixture.pixels,
                    fixture.width, fixture.height, fixture.width), fixture);
            ImageBoundaryTest.sameRetail(expected, ImageBoundaryTest.only(scanner.scan(image), fixture));
            final LocalizationResult packed = scanner.findRegionsGray(fixture.pixels, fixture.width,
                    fixture.height, fixture.width);
            final LocalizationResult found = scanner.findRegions(image);
            ImageBoundaryTest.sameRegions(packed, found);
            assertTrue(scanner.findRegions(image, LocalizationOptions.builder().symbologies().build())
                    .getRegions().isEmpty());
            final double[] c = fixture.region.getCorners();
            final Region reversed = Region.fromCorners(new double[] {c[6],c[7], c[4],c[5], c[2],c[3], c[0],c[1]},
                    fixture.width, fixture.height);
            final List<Region> proposals = Arrays.asList(Region.fromCorners(
                    new double[] {-1,0, 3,0, 3,3, -1,3}, fixture.width, fixture.height), reversed);
            ImageBoundaryTest.invalid(() -> awt.decodeRegions(image, Collections.singletonList(
                    new Region(0, 0, 1, 1, new double[] {0,0, 1,1, 0,1, 1,0}))), "invalid decoding region");
            final DecodingResult supplied = awt.decodeRegions(image, proposals);
            assertEquals(0.0, supplied.getLocalizationMs(), 0.0);
            ImageBoundaryTest.sameRetail(ImageBoundaryTest.only(raw.decodeRegionsGray(fixture.pixels,
                    fixture.width, fixture.height, fixture.width, proposals), fixture),
                    ImageBoundaryTest.only(supplied, fixture));
            assertTrue(awt.decodeRegions(image, proposals, DecodeOptions.builder().symbologies().build())
                    .getBarcodes().isEmpty());
            ImageBoundaryTest.only(awt.decodeRegions(image, found.getRegions()), fixture);
            assertEquals(1, awt.getExecutionInfo().getParticipantLimit());
            assertEquals(raw.getSupportedSymbologies(), awt.getSupportedSymbologies());
        }
        assertArrayEquals(before, samples);
    }

    static BufferedImage grayImage(final ImageBoundaryTest.Fixture fixture) {
        final BufferedImage image = new BufferedImage(fixture.width, fixture.height,
                BufferedImage.TYPE_BYTE_GRAY);
        System.arraycopy(fixture.pixels, 0,
                ((DataBufferByte) image.getRaster().getDataBuffer()).getData(), 0, fixture.pixels.length);
        return image;
    }

    @Test public void realAwtScanningPreservesFullEvidenceAndInheritedOwnerBehavior() throws Exception {
        final ImageBoundaryTest.Fixture fixture = ImageBoundaryTest.fixture(0);
        final BufferedImage gray = grayImage(fixture);
        final BufferedImage parent = new BufferedImage(fixture.width + 11, fixture.height + 7,
                BufferedImage.TYPE_BYTE_GRAY);
        final BufferedImage subimage = parent.getSubimage(5, 3, fixture.width, fixture.height);
        subimage.getRaster().setDataElements(0, 0, fixture.width, fixture.height, fixture.pixels);
        final byte[] before = ((DataBufferByte) gray.getRaster().getDataBuffer()).getData().clone();
        final Barcode retained;
        try (final ScannerAWT scanner = new ScannerAWT(ExecutionOptions.builder().maxParticipants(1).build())) {
            final Barcode raw = ImageBoundaryTest.only(scanner.scanGray(fixture.pixels,
                    fixture.width, fixture.height, fixture.width), fixture);
            retained = ImageBoundaryTest.only(scanner.scan(gray), fixture);
            ImageBoundaryTest.sameRetail(raw, retained);
            ImageBoundaryTest.sameRetail(raw, ImageBoundaryTest.only(scanner.scan(subimage), fixture));
            for (final int type : new int[] {BufferedImage.TYPE_INT_RGB, BufferedImage.TYPE_INT_ARGB,
                    BufferedImage.TYPE_3BYTE_BGR, BufferedImage.TYPE_4BYTE_ABGR}) {
                final BufferedImage color = new BufferedImage(fixture.width, fixture.height, type);
                final int[] row = new int[fixture.width];
                for (int y = 0; y < fixture.height; y++) {
                    for (int x = 0; x < fixture.width; x++) {
                        final int v = fixture.pixels[y * fixture.width + x] & 255;
                        row[x] = 0xff000000 | v << 16 | v << 8 | v;
                    }
                    color.setRGB(0, y, fixture.width, 1, row, 0, fixture.width);
                }
                ImageBoundaryTest.sameRetail(raw, ImageBoundaryTest.only(scanner.scan(color), fixture));
            }
            assertTrue(scanner.scan(gray, ScanOptions.builder().symbologies().build())
                    .getBarcodes().isEmpty());
            ImageBoundaryTest.invalid(() -> scanner.scan(null), "image required");
            ImageBoundaryTest.invalid(() -> scanner.scan(gray, null), "invalid decoding options");
            ImageBoundaryTest.sameRetail(raw, ImageBoundaryTest.only(scanner.scan(gray), fixture));
            assertFalse(scanner.findRegionsGray(fixture.pixels, fixture.width, fixture.height,
                    fixture.width).getRegions().isEmpty());
            assertEquals(1, scanner.getExecutionInfo().getParticipantLimit());
            assertTrue(scanner.scan(new BufferedImage(2, 2, BufferedImage.TYPE_INT_RGB))
                    .getBarcodes().isEmpty());
        }
        assertEquals(Symbology.EAN_UPC, retained.getSymbology());
        assertEquals(Optional.of("4004282542797"), retained.getText());
        assertArrayEquals(before, ((DataBufferByte) gray.getRaster().getDataBuffer()).getData());
    }
}
