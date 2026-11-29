// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.internal;

import java.io.File;
import java.io.IOException;
import java.io.OutputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.attribute.PosixFilePermissions;
import org.junit.Assume;
import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;
import static org.junit.Assert.*;

/**
 * Filesystem extraction security and Android class-resolution controls. Uses only test-created
 * temporary paths; POSIX-specific checks skip unsupported or privileged environments rather than
 * changing production policy.
 */
public class NativeFilesLoaderTest {
    /**
     * JUnit-managed temporary directory tree; all extraction-security files belong to this rule and
     * are cleaned up after each test.
     */
    @Rule public final TemporaryFolder temporary = new TemporaryFolder();

    /**
     * Uses an isolated class loader that rejects desktop/NIO filesystem classes; Android backend
     * selection must fail only for absent Android system APIs on a desktop JVM, never desktop type
     * resolution.
     */
    @Test public void androidFactoryDoesNotResolveDesktopOrNioTypes() throws Exception {
        final java.net.URL location = NativeFiles.class.getProtectionDomain().getCodeSource().getLocation();
        try (final java.net.URLClassLoader loader = new java.net.URLClassLoader(new java.net.URL[]{location}, null) {
            @Override protected Class<?> loadClass(final String name, final boolean resolve) throws ClassNotFoundException {
                if (name.startsWith("java.nio.file.") || name.contains("NativeDesktopFiles"))
                    throw new AssertionError("Android factory resolved desktop-only class " + name);
                return super.loadClass(name, resolve);
            }
        }) {
            final Class<?> files = loader.loadClass("de.firehead.barry.internal.NativeFiles");
            try {
                files.getMethod("forPlatform", boolean.class).invoke(null, true);
                fail("Desktop JVM unexpectedly has Android system classes");
            } catch (final java.lang.reflect.InvocationTargetException expected) {
                assertTrue(expected.getCause() instanceof IOException);
                assertTrue(expected.getCause().getMessage().contains("Android system filesystem API unavailable"));
            }
        }
    }

    /**
     * On POSIX filesystems, verifies exclusive extraction never follows a symlink or overwrites an
     * existing file and rejects a symlink extraction parent, preserving foreign bytes.
     */
    @Test public void rejectsSymlinkAndForeignExtractionFiles() throws Exception {
        final File parent = temporary.newFolder("private").getCanonicalFile();
        Assume.assumeTrue(Files.getFileStore(parent.toPath()).supportsFileAttributeView("posix"));
        final NativeFiles files = NativeFiles.forPlatform(false);
        final File owned = files.createDirectory(parent);
        final Path foreign = temporary.newFile("foreign").toPath();
        Files.write(foreign, new byte[]{1, 2, 3});
        final Path link = new File(owned, "libbarry.so.part").toPath();
        Files.createSymbolicLink(link, foreign);
        try { files.createFile(link.toFile()); fail("followed symlink"); }
        catch (final IOException expected) { assertArrayEquals(new byte[]{1, 2, 3}, Files.readAllBytes(foreign)); }
        Files.delete(link);
        Files.write(link, new byte[]{9});
        try { files.createFile(link.toFile()); fail("overwrote existing foreign file"); }
        catch (final IOException expected) { assertArrayEquals(new byte[]{9}, Files.readAllBytes(link)); }
        final Path directoryLink = new File(parent, "alias").toPath();
        Files.createSymbolicLink(directoryLink, owned.toPath());
        try { files.validateParent(directoryLink.toFile(), false); fail("accepted symlink parent"); }
        catch (final IOException expected) { assertTrue(expected.getMessage().contains("symlink")); }
    }

    /**
     * Verifies publication refuses an existing destination without modifying its contents, then
     * seals and publishes a completed private file and restores its permissions for test cleanup.
     */
    @Test public void atomicFinalizeRefusesExistingDestination() throws Exception {
        final File parent = temporary.newFolder("finalize").getCanonicalFile();
        final NativeFiles files = NativeFiles.forPlatform(false);
        final File owned = files.createDirectory(parent);
        final File partial = new File(owned, "libbarry.so.part");
        final File destination = new File(owned, "libbarry.so");
        try (final OutputStream output = files.createFile(partial)) { output.write(1); }
        Files.write(destination.toPath(), new byte[]{7});
        try { files.move(partial, destination); fail("replaced foreign destination"); }
        catch (final IOException expected) { assertArrayEquals(new byte[]{7}, Files.readAllBytes(destination.toPath())); }
        Files.delete(destination.toPath());
        files.seal(partial);
        files.move(partial, destination);
        assertFalse(partial.exists());
        assertArrayEquals(new byte[]{1}, Files.readAllBytes(destination.toPath()));
        // Restore permissions only for this test file so TemporaryFolder can clean up on Windows.
        destination.setWritable(true, true);
    }

    /**
     * On POSIX under an unprivileged account, removes parent write permission and requires failed
     * extraction to leave it empty; restores permissions in finally for test cleanup.
     */
    @Test public void unwritableExtractionFailsWithoutCreatingLibrary() throws Exception {
        final File parent = temporary.newFolder("unwritable").getCanonicalFile();
        Assume.assumeTrue(Files.getFileStore(parent.toPath()).supportsFileAttributeView("posix"));
        Files.setPosixFilePermissions(parent.toPath(), PosixFilePermissions.fromString("r-x------"));
        try {
            Assume.assumeFalse("Privileged test user bypasses filesystem permissions", Files.isWritable(parent.toPath()));
            try { NativeFiles.forPlatform(false).createDirectory(parent); fail("created directory in unwritable parent"); }
            catch (final IOException expected) { assertEquals(0, parent.list().length); }
        } finally { Files.setPosixFilePermissions(parent.toPath(), PosixFilePermissions.fromString("rwx------")); }
    }
}
