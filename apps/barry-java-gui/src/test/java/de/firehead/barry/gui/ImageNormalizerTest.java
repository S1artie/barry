// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.gui;

import java.awt.image.BufferedImage;
import java.io.File;
import java.nio.file.Files;
import java.util.OptionalInt;
import javax.imageio.ImageIO;
import org.junit.Test;
import static org.junit.Assert.*;

/** Pixel-level controls for the Java image boundary, independent of native inference. */
public final class ImageNormalizerTest {
    /**
     * Locks down rounded white-alpha compositing, integer luma and display parity.
     *
     * @throws Exception if fixture preparation or bounded coordination fails
     */
    @Test public void alphaOverWhiteAndIntegerLumaAreExplicit() throws Exception {
        final BufferedImage image = new BufferedImage(6, 1, BufferedImage.TYPE_INT_ARGB);
        final int[] colors = {0xffff0000, 0xff00ff00, 0xff0000ff, 0x00123456, 0x80ff0000, 0xff000000};
        image.setRGB(0, 0, 6, 1, colors, 0, 6);
        final ImageNormalizer.Frame frame = ImageNormalizer.normalize(image, 1, "control");
        assertArrayEquals(new byte[]{76, (byte)150, 29, (byte)255, (byte)165, 0}, frame.pixels);
        for (int x = 0; x < frame.width; x++) {
            final int gray = frame.pixels[x] & 255;
            assertEquals((gray << 16) | (gray << 8) | gray, frame.display.getRGB(x, 0) & 0xffffff);
        }
    }
    /**
     * Checks every EXIF transform against explicit pixel order and dimension controls.
     *
     * @throws Exception if fixture preparation or bounded coordination fails
     */
    @Test public void allEightOrientationsHaveGoldenPixels() throws Exception {
        final BufferedImage image = new BufferedImage(3, 2, BufferedImage.TYPE_INT_RGB);
        for (int i = 0; i < 6; i++) { final int g = i + 1; image.setRGB(i % 3, i / 3, (g << 16) | (g << 8) | g); }
        final byte[][] expected = {
            {1,2,3,4,5,6}, {3,2,1,6,5,4}, {6,5,4,3,2,1}, {4,5,6,1,2,3},
            {1,4,2,5,3,6}, {4,1,5,2,6,3}, {6,3,5,2,4,1}, {3,6,2,5,1,4}
        };
        for (int orientation = 1; orientation <= 8; orientation++) {
            final ImageNormalizer.Frame f = ImageNormalizer.normalize(image, orientation, "control");
            assertEquals(orientation < 5 ? 3 : 2, f.width);
            assertEquals(orientation < 5 ? 2 : 3, f.height);
            assertArrayEquals("orientation " + orientation, expected[orientation - 1], f.pixels);
        }
    }
    /**
     * Exercises actual ImageIO loading, automatic orientation and explicit override.
     *
     * @throws Exception if fixture preparation or bounded coordination fails
     */
    @Test public void imageIoPngLoadsActualNormalizedPixels() throws Exception {
        final File file = File.createTempFile("barry-image-", ".png");
        try {
            final BufferedImage image = new BufferedImage(2, 1, BufferedImage.TYPE_INT_ARGB);
            image.setRGB(0, 0, 0xffff0000); image.setRGB(1, 0, 0x00000000);
            assertTrue(ImageIO.write(image, "PNG", file));
            assertFalse(ImageNormalizer.exifOrientation(file).isPresent());
            final ImageNormalizer.Frame f = ImageNormalizer.load(file, OptionalInt.empty());
            assertArrayEquals(new byte[]{76, (byte)255}, f.pixels);
            assertEquals(1, f.orientation);
            assertArrayEquals(new byte[]{(byte)255, 76},
                ImageNormalizer.load(file, OptionalInt.of(2)).pixels);
        } finally { Files.deleteIfExists(file.toPath()); }
    }
    /**
     * Checks inline TIFF orientation parsing in both permitted byte orders.
     *
     * @throws Exception if fixture preparation or bounded coordination fails
     */
    @Test public void readsLittleAndBigEndianExifControls() throws Exception {
        final byte[][] tiffs = {
            {73,73,42,0,8,0,0,0,1,0,18,1,3,0,1,0,0,0,6,0,0,0,0,0,0,0},
            {77,77,0,42,0,0,0,8,0,1,1,18,0,3,0,0,0,1,0,8,0,0,0,0,0,0}
        };
        for (int i = 0; i < tiffs.length; i++) {
            final File file = File.createTempFile("barry-exif-", ".tif");
            try {
                Files.write(file.toPath(), tiffs[i]);
                assertEquals(OptionalInt.of(i == 0 ? 6 : 8), ImageNormalizer.exifOrientation(file));
            }
            finally { Files.deleteIfExists(file.toPath()); }
        }
    }
    /**
     * Ensures unsupported input reports the ImageIO boundary rather than invoking JNI.
     *
     * @throws Exception if fixture preparation or bounded coordination fails
     */
    @Test public void unsupportedImageIsActionable() throws Exception {
        final File file = File.createTempFile("barry-unsupported-", ".data");
        try {
            Files.write(file.toPath(), new byte[]{1,2,3,4});
            try { ImageNormalizer.load(file, OptionalInt.empty()); fail("accepted unsupported format"); }
            catch (final java.io.IOException expected) { assertTrue(expected.getMessage().contains("ImageIO")); }
        } finally { Files.deleteIfExists(file.toPath()); }
    }
}
