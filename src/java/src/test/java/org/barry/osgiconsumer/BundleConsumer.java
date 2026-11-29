// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT
package org.barry.osgiconsumer;

import de.firehead.barry.symbologies.EanUpcSubtype;
import de.firehead.barry.Region;
import de.firehead.barry.RegionDecoderAWT;
import de.firehead.barry.Scanner;
import de.firehead.barry.ScannerAWT;
import de.firehead.barry.symbologies.Symbology;
import de.firehead.barry.input.DecodeOptions;
import de.firehead.barry.input.ExecutionOptions;
import de.firehead.barry.input.LocalizationOptions;
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.input.symbologies.EanUpcOptions;
import de.firehead.barry.input.symbologies.EanUpcOptions.SupplementPolicy;
import de.firehead.barry.output.Barcode;
import de.firehead.barry.output.DecodingResult;
import de.firehead.barry.output.EanUpcDetails;
import de.firehead.barry.output.ExactPayloadDetails;
import java.awt.image.BufferedImage;
import java.awt.image.DataBufferByte;
import java.util.Arrays;
import java.util.List;
import java.util.Optional;

/** Actual bundle-side public API use; this class is copied into a separate consumer bundle. */
public final class BundleConsumer {
    private BundleConsumer() { }

    /**
     * Decodes raw and AWT images and returns public type identities and an immutable barcode.
     *
     * @param pixels complete raw grayscale fixture
     * @param width fixture width in pixels
     * @param height fixture height in pixels
     * @return public API type identities followed by an immutable barcode
     */
    public static Object[] run(final byte[] pixels, final int width, final int height) {
        final EanUpcOptions retail = EanUpcOptions.builder().subtypes(EanUpcSubtype.EAN_13)
                .supplement(SupplementPolicy.IGNORE).build();
        final ScanOptions options = ScanOptions.builder().budgetMs(5000).symbologies(retail).build();
        final ExecutionOptions execution = ExecutionOptions.builder().maxParticipants(1).build();
        final BufferedImage image = new BufferedImage(width, height, BufferedImage.TYPE_BYTE_GRAY);
        final byte[] imagePixels = ((DataBufferByte) image.getRaster().getDataBuffer()).getData();
        System.arraycopy(pixels, 0, imagePixels, 0, pixels.length);
        final byte[] before = pixels.clone();
        final Barcode raw;
        final Barcode awt;
        try (final Scanner scanner = new Scanner(execution);
                final ScannerAWT adapter = new ScannerAWT(execution);
                final RegionDecoderAWT supplied = new RegionDecoderAWT(execution)) {
            raw = only(scanner.scanGray(pixels, width, height, width, options));
            awt = only(adapter.scan(image, options));
            if (!Arrays.equals(raw.getCorners(), awt.getCorners())
                    || raw.getLeft() != awt.getLeft() || raw.getTop() != awt.getTop()
                    || raw.getRight() != awt.getRight() || raw.getBottom() != awt.getBottom()
                    || raw.getFitError() != awt.getFitError()) {
                throw new AssertionError("raw/AWT owned geometry differs");
            }
            final EanUpcDetails left = (EanUpcDetails) raw.getDetails();
            final EanUpcDetails right = (EanUpcDetails) awt.getDetails();
            if (left.getVotes() != right.getVotes() || left.getScanlines() != right.getScanlines()
                    || left.getSubtype() != right.getSubtype()
                    || !left.getSupplement().equals(right.getSupplement())) {
                throw new AssertionError("raw/AWT retail evidence differs");
            }
            final Region region = Region.fromCorners(raw.getCorners(), width, height);
            if (!Arrays.equals(region.getCorners(), raw.getCorners())) {
                throw new AssertionError("shared root geometry differs");
            }
            final List<Region> found = adapter.findRegions(image,
                    LocalizationOptions.builder().symbologies(retail).build()).getRegions();
            final DecodingResult decoded = supplied.decodeRegions(image, found,
                    DecodeOptions.builder().symbologies(retail).build());
            if (decoded.getLocalizationMs() != 0.0 || decoded.getBarcodes().stream().noneMatch(
                    (final Barcode record) -> raw.getText().equals(record.getText()))) {
                throw new AssertionError("supplied AWT decoder lost the localized fixture");
            }
        }
        if (!Arrays.equals(before, pixels) || !Arrays.equals(before, imagePixels)) {
            throw new AssertionError("borrowed pixels changed");
        }
        // Both snapshots are read after their native owners have drained and closed.
        if (!raw.getText().equals(awt.getText()) || !Arrays.equals(raw.getCorners(), awt.getCorners())) {
            throw new AssertionError("closed owner invalidated snapshot");
        }
        return new Object[]{Scanner.class, ScanOptions.class, Barcode.class,
                retail.getClass(), raw.getSymbology().getDeclaringClass(), RegionDecoderAWT.class,
                ExactPayloadDetails.class, raw};
    }

    private static Barcode only(final DecodingResult result) {
        if (result.getBarcodes().size() != 1) throw new AssertionError("exact fixture multiplicity");
        final Barcode barcode = result.getBarcodes().get(0);
        if (barcode.getSymbology() != Symbology.EAN_UPC
                || !barcode.getText().equals(Optional.of("4004282542797"))
                || !(barcode.getDetails() instanceof EanUpcDetails)
                || !barcode.getDetails().isTextAvailable()) {
            throw new AssertionError("fixture payload or typed details differ");
        }
        final EanUpcDetails details = (EanUpcDetails) barcode.getDetails();
        if (details.getVotes() < 2 || details.getScanlines() < details.getVotes()
                || details.getSubtype() != EanUpcSubtype.EAN_13 || details.getSupplement().isPresent()) {
            throw new AssertionError("retail subtype, supplement or linear evidence differs");
        }
        final double[] corners = barcode.getCorners();
        if (corners.length != 8) throw new AssertionError("missing geometry");
        for (final double coordinate : corners) {
            if (!Double.isFinite(coordinate)) throw new AssertionError("nonfinite geometry");
        }
        corners[0] = Double.NaN;
        if (!Double.isFinite(barcode.getCorners()[0])) throw new AssertionError("live corner array");
        return barcode;
    }
}
