// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
package example;

import static org.junit.Assert.*;

import android.content.Context;
import android.graphics.Bitmap;
import android.net.Uri;
import android.os.Build;
import android.os.Looper;
import android.os.Process;
import android.system.Os;
import android.system.StructStat;
import android.util.Log;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import de.firehead.barry.NativeLibrary;
import java.io.DataInputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import org.junit.Test;
import org.junit.runner.RunWith;

/** Run each method in a fresh instrumentation process: loader failures are cached. */
@RunWith(AndroidJUnit4.class)
public final class FixtureTest {
    private final Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();

    /**
     * Checks the native process ABI, PNG pixels, alpha, loading, private modes and committed output.
     *
     * @throws Exception if the runtime, installation or test inputs are unsuitable
     */
    @Test public void firstScan() throws Exception {
        assertNotSame(Looper.getMainLooper(), Looper.myLooper());
        final String abi = Build.SUPPORTED_ABIS[0];
        final String architecture = System.getProperty("os.arch");
        final boolean is64Bit = Process.is64Bit();
        Log.i("BarryFirst", "deviceAbi=" + abi + " os.arch=" + architecture + " is64Bit=" + is64Bit);
        assertTrue("Expected a 64-bit Android process", is64Bit);
        assertTrue("Unsupported device ABI: " + abi, "arm64-v8a".equals(abi) || "x86_64".equals(abi));
        assertEquals("Use a native process matching the device ABI",
                "arm64-v8a".equals(abi) ? "aarch64" : "x86_64", architecture);
        final byte[] expected = new byte[405 * 100];
        try (final DataInputStream input = new DataInputStream(context.getAssets().open("barry.gray"))) {
            input.readFully(expected);
            assertEquals(-1, input.read());
        }
        final byte[] actual = Pixels.read(context.getAssets());
        assertArrayEquals(expected, actual);
        final Bitmap colors = Bitmap.createBitmap(new int[] {0, 0xffff0000, 0xff00ff00, 0xff0000ff},
                2, 2, Bitmap.Config.ARGB_8888);
        try {
            assertArrayEquals(new byte[] {-1, 76, (byte) 150, 29}, Pixels.convert(colors));
        } finally {
            colors.recycle();
        }
        final File directory = new File(context.getCodeCacheDir(), "barry");
        final boolean privateRoute = "private".equals(InstrumentationRegistry.getArguments().getString("route"));
        if (privateRoute) {
            if (!directory.exists()) Os.mkdir(directory.getPath(), 0700);
            Os.chmod(directory.getPath(), 0500);
        }
        Loader.open(context);
        if (privateRoute) {
            final StructStat stat = Os.lstat(directory.getPath());
            assertEquals(Process.myUid(), stat.st_uid);
            assertEquals(0700, stat.st_mode & 07777);
        }
        final String report = Scan.run(actual);
        assertTrue(report, report.startsWith("CODE_39: BARRY\n"));
        assertTrue(report, report.endsWith("Fixture matched"));
    }

    private ImageInput.Frame image(final String name) throws IOException {
        final File file = File.createTempFile("frame", ".png", context.getCacheDir());
        try {
            try (final InputStream in = context.getAssets().open("cases/" + name + ".png");
                    final FileOutputStream out = new FileOutputStream(file)) {
                final byte[] buffer = new byte[8192];
                int count;
                while ((count = in.read(buffer)) != -1) out.write(buffer, 0, count);
            }
            return ImageInput.load(context.getContentResolver(), Uri.fromFile(file));
        } finally {
            assertTrue(file.delete());
        }
    }

    private static String scan(final Scan scanner, final ImageInput.Frame frame, final boolean code39) {
        return scanner.frame(frame.getPixels(), frame.getWidth(), frame.getHeight(), 30000, code39);
    }

    /**
     * Uses local documents on the real worker path across changes of size, content and selection.
     *
     * @throws IOException if a test document or the selected runtime cannot be opened
     */
    @Test public void userFrames() throws IOException {
        Loader.open(context);
        final String retained;
        try (final Scan scanner = new Scan()) {
            final ImageInput.Frame other = image("other");
            retained = scan(scanner, other, false);
            final String filtered = scan(scanner, other, true);
            assertTrue(filtered, filtered.contains("No read this run"));
            final String partial = scanner.frame(other.getPixels(), other.getWidth(), other.getHeight(), 1, false);
            assertTrue(partial, partial.contains("No read before stop") && partial.contains("DEADLINE"));
            assertThrows(IllegalArgumentException.class, () -> scanner.frame(
                    other.getPixels(), other.getWidth(), other.getHeight() + 1, 1, false));
            final ImageInput.Frame multiple = image("multiple");
            final String both = scan(scanner, multiple, false);
            assertTrue(both, both.contains("DATA_MATRIX: \"DM\"") && both.contains("CODE_39: \"BARRY\""));
            final String code39 = scan(scanner, multiple, true);
            assertTrue(code39, code39.contains("CODE_39: \"BARRY\"") && !code39.contains("DATA_MATRIX"));
            final String binary = scan(scanner, image("binary"), false);
            assertTrue(binary, binary.contains("DATA_MATRIX: <unavailable>") && binary.contains("2 bytes: 00 ff"));
            final String blank = scan(scanner, image("blank"), false);
            assertTrue(blank, blank.contains("No read this run") && blank.contains("Complete")
                    && !blank.contains("DATA_MATRIX") && !blank.contains("CODE_39"));
        }
        assertTrue(retained, retained.contains("DATA_MATRIX: \"DM\"") && retained.contains("2 bytes: 44 4d")
                && retained.contains("bounds=") && retained.contains("corners="));
    }

    /** Rejects automatic loading without an explicit Android route. */
    @Test public void noImplicitRoute() {
        rejected(NativeLibrary::load);
    }

    /** Rejects a missing packaged file even when the JAR contains valid resources. */
    @Test public void missingFile() {
        final File absent = new File(context.getFilesDir(), "absent/libbarry.so");
        rejected(() -> NativeLibrary.loadPackaged(absent));
    }

    /**
     * Changes one byte while preserving file size and uses a sealed canonical file.
     *
     * @throws IOException if the installed file cannot be read or staged
     */
    @Test public void alteredFile() throws IOException {
        final File source = new File(context.getApplicationInfo().nativeLibraryDir, "libbarry.so");
        final File directory = new File(context.getCacheDir(), "altered").getCanonicalFile();
        assertTrue(directory.mkdir());
        assertTrue(directory.setWritable(false, false));
        assertTrue(directory.setWritable(true, true));
        final File changed = new File(directory, "libbarry.so");
        assertTrue(changed.createNewFile());
        try {
            try (final InputStream in = new java.io.FileInputStream(source);
                    final FileOutputStream out = new FileOutputStream(changed)) {
                final int first = in.read();
                assertNotEquals(-1, first);
                out.write(first ^ 1);
                final byte[] block = new byte[8192];
                int count;
                while ((count = in.read(block)) != -1) out.write(block, 0, count);
            }
            assertTrue(changed.setReadOnly());
            assertEquals(source.length(), changed.length());
            final UnsatisfiedLinkError error = rejected(() -> NativeLibrary.loadPackaged(changed));
            assertTrue(error.toString(), error.getMessage().contains("SHA-256 mismatch"));
        } finally {
            assertTrue(changed.delete());
            assertTrue(directory.delete());
        }
    }

    private static UnsatisfiedLinkError rejected(final Runnable load) {
        final UnsatisfiedLinkError first = assertThrows(UnsatisfiedLinkError.class, load::run);
        assertSame(first, assertThrows(UnsatisfiedLinkError.class, NativeLibrary::load));
        return first;
    }
}
