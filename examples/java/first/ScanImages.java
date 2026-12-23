// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
package example;

import de.firehead.barry.Scanner;
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.input.symbologies.SymbologyOptions;
import de.firehead.barry.output.DecodingResult;
import de.firehead.barry.symbologies.Symbology;
import java.io.File;
import java.io.IOException;

/** Scans one file or a sequence of files on a single owner, without a display server. */
public final class ScanImages {
    private ScanImages() { }

    /**
     * Decodes each file's first frame and reports reads in its oriented pixel coordinates.
     *
     * <p>File decoding precedes submission. Each synchronous scan starts its own budget;
     * don't restart the clock or replay a frame after a partial result. Only the current
     * frame is in flight. Results remain valid after the pixels are released.
     *
     * @param args {@code ALL} or a family name, positive milliseconds per scan, then PNG/JPEG paths
     * @throws IOException if a file cannot be decoded
     * @throws IllegalArgumentException if the arguments or frame are invalid
     * @throws IllegalStateException if the native owner fails
     * @throws UnsatisfiedLinkError if the runtime cannot be loaded
     */
    public static void main(final String[] args) throws IOException {
        if (args.length < 3) {
            throw new IllegalArgumentException("Usage: ScanImages ALL|FAMILY BUDGET_MS IMAGE [IMAGE ...]");
        }
        final ScanOptions.Builder builder = ScanOptions.builder().budgetMs(Long.parseLong(args[1]));
        if (!"ALL".equals(args[0])) {
            builder.symbologies(SymbologyOptions.defaultsFor(Symbology.valueOf(args[0])));
        }
        final ScanOptions options = builder.build();
        try (final Scanner scanner = new Scanner()) {
            for (int i = 2; i < args.length; i++) {
                final ImageInput.Frame frame;
                try {
                    frame = ImageInput.load(new File(args[i]));
                } catch (final IOException error) {
                    throw new IOException("Invalid image for frame " + (i - 1) + ": " + args[i], error);
                }
                final int width = frame.getWidth();
                final int height = frame.getHeight();
                final DecodingResult result = scanner.scanGray(frame.getPixels(), width, height, width, options);
                System.out.println("Frame " + (i - 1) + ": " + width + "x" + height);
                System.out.println(ScanReport.describeFrame(result));
            }
        }
    }
}
