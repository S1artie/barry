// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
package example;

import de.firehead.barry.Scanner;
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.input.symbologies.Code39Options;
import de.firehead.barry.output.DecodingResult;

/** One owner per selected batch, confined to the picker worker. */
final class Scan implements AutoCloseable {
    private final Scanner scanner = new Scanner();

    String frame(final byte[] gray, final int width, final int height, final long budgetMs,
            final boolean code39) {
        final ScanOptions.Builder options = ScanOptions.builder().budgetMs(budgetMs);
        if (code39) options.symbologies(Code39Options.defaults());
        return ScanReport.describeFrame(scanner.scanGray(gray, width, height, width, options.build()));
    }

    /** {@inheritDoc} */
    @Override public void close() { scanner.close(); }

    static String run(final byte[] gray) {
        final DecodingResult result;
        try (final Scanner fixture = new Scanner()) {
            result = fixture.scanGray(gray, 405, 100, 405);
        }
        return ScanReport.describe(result) + (ScanReport.matchesFixture(result)
                ? "\nFixture matched" : "\nFixture mismatch");
    }
}
