// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
package example;

import android.content.Context;
import de.firehead.barry.NativeLibrary;
import java.io.File;
import java.io.IOException;

/** Requires the actual extracted file selected for this process ABI. */
final class Loader {
    private Loader() { }

    static void open(final Context context) throws IOException {
        final File directory = new File(context.getApplicationInfo().nativeLibraryDir);
        final File library = new File(directory.getCanonicalFile(), "libbarry.so");
        NativeLibrary.loadPackaged(library);
    }
}
