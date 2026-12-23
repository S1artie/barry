// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
package example;

import java.nio.charset.StandardCharsets;

/** Only construct on the picker worker after authenticating the packaged Barry library. */
final class Scan implements AutoCloseable {
    static { System.loadLibrary("first_scan"); }
    private long handle = open();

    String frame(final byte[] gray, final int width, final int height, final long budgetMs,
            final boolean code39) {
        if (budgetMs <= 0) throw new IllegalArgumentException("Expected a finite positive budget");
        return read(gray, width, height, budgetMs, code39, false);
    }

    private String read(final byte[] gray, final int width, final int height, final long budgetMs,
            final boolean code39, final boolean fixture) {
        if (handle == 0) throw new IllegalStateException("Closed scanner");
        return new String(scan(handle, gray, width, height, budgetMs, code39, fixture), StandardCharsets.UTF_8);
    }

    /** {@inheritDoc} */
    @Override public void close() {
        if (handle != 0) {
            release(handle);
            handle = 0;
        }
    }

    static String run(final byte[] gray) {
        try (final Scan scanner = new Scan()) {
            return scanner.read(gray, 405, 100, 0, false, true);
        }
    }

    private static native long open();
    private static native byte[] scan(final long handle, final byte[] gray, final int width,
            final int height, final long budgetMs, final boolean code39, final boolean fixture);
    private static native void release(final long handle);
}
