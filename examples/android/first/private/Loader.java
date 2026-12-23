// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
package example;

import android.content.Context;
import android.os.Process;
import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;
import android.system.StructStat;
import de.firehead.barry.NativeLibrary;
import java.io.File;
import java.io.IOException;

/** Only for deployments permitting execution from internal app-private storage. */
final class Loader {
    private static boolean loaded;

    private Loader() { }

    static synchronized void open(final Context context) throws IOException {
        if (loaded) return; // Activity recreation must not reinitialize a loaded classloader.
        final File directory = new File(context.getCodeCacheDir().getCanonicalFile(), "barry");
        try {
            try {
                Os.mkdir(directory.getPath(), 0700);
            } catch (final ErrnoException error) {
                // A concurrent process may have created it. Validate that entry just as strictly.
                if (error.errno != OsConstants.EEXIST) throw error;
            }
            if (!directory.equals(directory.getCanonicalFile())) {
                throw new IOException("Noncanonical private directory");
            }
            final StructStat before = Os.lstat(directory.getPath());
            if (!OsConstants.S_ISDIR(before.st_mode) || before.st_uid != Process.myUid()) {
                throw new IOException("Expected an app-owned directory");
            }
            Os.chmod(directory.getPath(), 0700);
            final StructStat after = Os.lstat(directory.getPath());
            if (before.st_dev != after.st_dev || before.st_ino != after.st_ino
                    || (after.st_mode & 07777) != 0700 || after.st_uid != Process.myUid()) {
                throw new IOException("Private directory changed or mode 0700 unavailable");
            }
        } catch (final ErrnoException error) {
            throw new IOException("Cannot secure Barry's code cache", error);
        }
        NativeLibrary.initialize(directory);
        NativeLibrary.load();
        loaded = true;
    }
}
