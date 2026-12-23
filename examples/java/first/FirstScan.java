// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
package example;

import de.firehead.barry.Scanner;
import de.firehead.barry.output.DecodingResult;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Paths;

/** Scans the supplied raw fixture using just one Barry runtime. */
public final class FirstScan {
    private FirstScan() { }

    /**
     * Reads one tightly packed grayscale frame and prints its committed results.
     *
     * @param args path to the supplied {@code barry.gray}
     * @throws IOException if the file cannot be read or is not the expected size
     * @throws IllegalArgumentException if the path argument is missing or ambiguous
     * @throws IllegalStateException if the fixture does not yield the expected read
     */
    public static void main(final String[] args) throws IOException {
        if (args.length != 1) throw new IllegalArgumentException("Usage: FirstScan barry.gray");
        final byte[] gray = Files.readAllBytes(Paths.get(args[0]));
        if (gray.length != 405 * 100) throw new IOException("Expected 405 x 100 grayscale bytes");
        final DecodingResult result;
        try (final Scanner scanner = new Scanner()) {
            result = scanner.scanGray(gray, 405, 100, 405);
        }
        System.out.println(ScanReport.describe(result));
        if (!ScanReport.matchesFixture(result)) throw new IllegalStateException("Fixture mismatch");
    }
}
